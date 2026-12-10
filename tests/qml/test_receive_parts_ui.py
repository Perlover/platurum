"""Platurum, track receive-parts-ui (BR-540; plan v1 D1-D3, D6 + check E1, E2, E5, E10): «Can receive» shown as ONE
figure is M («in parts up to ≈ M», QEWallet.lightningCanReceiveParts) everywhere, «≈» before it while M is above the
one-payment figure X (lightningCanReceive), no «≈» when M = X (one channel).

The acceptance wallet of the brief: channels taking 236 000 and 100 000 sat — X = 236 000, M = max(236 000, 78/100 of
336 000 = 262 080) = 262 080 (the brief's literals; the stubs give these two figures, the formula is not under test
here). The fiat stub of test_amounts_tile: 1 sat = 0.0001 EUR, so 262 080 sat = 26.21 EUR, 236 000 sat = 23.60 EUR.

Behaviour (real QML, offscreen, the app's Material style, the real QEConfig formatting):
- TestHomeTile (N1, E2): the real HomeTab over the stub wallet of test_amounts_tile — «↙» shows «≈ 262 080», its fiat
  value is M's, the part's button text (the screen reader) says «Can receive: ≈ 262 080 sat»; the hidden worst-case
  fiat probe of the row has ONE «≈»; a wallet with M = X: «236 000» without «≈»; above one bitcoin the whole bitcoins
  stay bold after «≈».
- TestSheet (N2b, T1, T2, T4): the real ExplainMoneySheet over hand-made maps — the «Lightning» window's link
  «Can receive: ≈ 262 080 sat» (M of the map, `canReceiveOne` = X), «Can receive: 236 000 sat» when they are equal; the
  «Can receive» window's total row is named «In one payment» while the row «In parts — up to ≈» is shown, «Can receive»
  otherwise; the example's total is «In one payment»; the item «One channel.» no longer says «go by this amount».
- TestSheetLinkWraps (T1, fix round 1: reviews A 3, B N1): the same link at large text sizes, where it takes two lines
  (the phone's 360 dp; the app's 150 % and the phone's font 1.3 / 1.5) — where «≈ N sat» fits a line, «≈» stays on the
  line of the figure; where it does not (BTC at 1.5), the figure with its unit stays whole on its line and «≈» ends the
  line above. Where the text breaks is read by the scene's twin TextEdit (approxLines), which lays the text out as
  drawn (its line count is the text's, asserted).
Linter (reads product files as text): TestBalanceAndChannelsRows (N3) — the «Can receive» row of BalanceDetailsPage.qml
and the «You can receive» row of ChannelsTab.qml (with ChannelsAmountRow) cut out as text, over the stub wallet: both
show «≈ 262 080» and its fiat value 26.21 EUR; with M = X «236 000» without «≈».
Expected values: the brief's literals and the hand-computed fiat values above, never read from the code under test.
"""
import json
import unittest

from .test_amounts_tile import _run, _home_scene
from .explain_money_scene import run_sheet, digits
from .test_qml_amounts_never_cut import _component, _enclosing

NB = '\u00a0'
APPROX = '\u2248' + NB


def spaced(text):
    return (text or '').replace(NB, ' ')


# --- N1: the home tile -----------------------------------------------------------------------------------------------

def _tile_scene():
    scene = _home_scene(360).replace('    function state() {', '    function state0() {', 1).rstrip()
    assert scene.endswith('}')
    return scene[:-1] + r'''
    function lnPart() { return find(tab, 'homePartLightning') }
    function fiatOf(base) {
        var ln = lnPart(), a = find(ln, base + 'Right'), b = find(ln, base + 'Below')
        var v = a && a.visible ? a : (b && b.visible ? b : null)
        return v ? v.amountText : null
    }
    function state() {
        var s = JSON.parse(state0())
        var p = find(lnPart(), 'homeReceiveWorstProbe')
        var r = find(lnPart(), 'homePartReceive')
        s.receiveFiat = fiatOf('homeFiatReceive')
        s.worst = p ? p.text : null
        s.receiveMarkup = r ? all(r, function(x) {
            return x.font !== undefined && x.textFormat === Text.StyledText && x.visible && typeof x.text === 'string'
                && x.text !== '' }, []).map(function(x) { return x.text }) : null
        return JSON.stringify(s)
    }
}
'''


class TestHomeTile(unittest.TestCase):
    """N1, E2 — the real HomeTab, 360 dp at 100 %, fiat on with a rate"""

    @classmethod
    def setUpClass(cls):
        # 'a': X 236 000, M 262 080 (two channels); 'b': X = M = 236 000 (one channel; the run's 'other' state)
        cls.out = _run('home', _tile_scene(), fx=(True, True),
                       wallets={'a': [673_287, 236_000, True, 262_080], 'b': [12_345, 236_000, True, 236_000]})
        # above one bitcoin: X 100 000 000, M 123 456 789
        cls.big = _run('home', _tile_scene(), fx=(True, True),
                       wallets={'a': [673_287, 100_000_000, True, 123_456_789], 'b': [0, 0, True, 0]})

    def test_the_figure_is_m_with_its_sign(self):
        r = self.out
        self.assertEqual([], r['pythonErrors'])
        f = r['first']
        self.assertEqual(APPROX, f['receive'][:2], f['receive'])
        self.assertEqual('262 080', spaced(f['receive'][2:]))

    def test_its_fiat_value_is_m_s(self):
        self.assertEqual('≈ 26.21', spaced(self.out['first']['receiveFiat']))

    def test_the_button_text_says_the_same(self):
        self.assertEqual('Lightning, Can send: 673 287 sat, Can receive: ≈ 262 080 sat',
                         spaced(self.out['first']['ln']['button']))

    def test_e2_the_worst_fiat_probe_has_one_sign(self):
        worst = self.out['first']['worst']
        self.assertEqual(1, worst.count('≈'), worst)

    def test_one_channel_no_sign(self):
        o = self.out['other']
        self.assertEqual('236 000', spaced(o['receive']))
        self.assertEqual('≈ 23.60', spaced(o['receiveFiat']))
        self.assertEqual('Lightning, Can send: 12 345 sat, Can receive: 236 000 sat', spaced(o['ln']['button']))

    def test_above_one_bitcoin_the_whole_bitcoins_stay_bold(self):
        f = self.big['first']
        self.assertEqual([], self.big['pythonErrors'])
        self.assertIn('≈&nbsp;<b>1</b> 23 456 789', f['receiveMarkup'])


# --- N2b, T1, T2, T4: the sheet --------------------------------------------------------------------------------------

def _ln_map(m, x):
    return {'kind': 'lightning', 'total': 500_000, 'frozen': 0, 'canSend': 400_000, 'canReceive': m,
            'canReceiveOne': x, 'rows': [], 'backups': 0, 'channels': 2, 'gen': 1}


def _recv_map(x, m):
    return {'kind': 'canReceive', 'total': x, 'parts': m, 'rows': [], 'backups': 0, 'channels': 2, 'counted': 2,
            'anyOpen': True, 'gen': 1}


class TestSheet(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        jobs = [dict(name='approx', topic='lightning', maps={'lightning': _ln_map(262_080, 236_000)}),
                dict(name='one', topic='lightning', maps={'lightning': _ln_map(236_000, 236_000)}),
                dict(name='parts', topic='canReceive', maps={'canReceive': _recv_map(236_000, 262_080)}),
                dict(name='single', topic='canReceive', maps={'canReceive': _recv_map(236_000, 236_000)})]
        out = run_sheet(jobs, keep_texts=True)
        cls.runs = {r['job']: r for r in out['runs']}

    def test_t1_the_link_says_m_with_its_sign(self):
        self.assertEqual('Can receive: ≈ 262 080 sat', spaced(self.runs['approx']['receiveLinkText']['text']))
        self.assertEqual('Can receive: 236 000 sat', spaced(self.runs['one']['receiveLinkText']['text']))

    def test_t2_the_total_of_can_receive_is_named_by_what_it_is(self):
        p, s = self.runs['parts'], self.runs['single']
        self.assertEqual(('In one payment', 236_000), (p['total']['texts'][0], digits(p['total']['texts'][1])))
        self.assertEqual('In parts — up to ≈', p['parts']['texts'][0])
        self.assertEqual(262_080, digits(p['parts']['texts'][1]))
        self.assertEqual(('Can receive', 236_000), (s['total']['texts'][0], digits(s['total']['texts'][1])))

    def test_t2_the_example_total(self):
        texts = self.runs['parts']['example']['texts']
        self.assertIn('In one payment', texts)
        self.assertNotIn('Total', texts)

    def test_t4_one_channel_item(self):
        items = ' '.join(self.runs['parts']['items']['texts'])
        self.assertIn('a wallet or an LNURL-withdraw service that does not split can send at most what fits into one '
                      'channel', items)
        self.assertNotIn('go by this amount', items)
        self.assertNotIn('cannot be counted on', items)


class TestSheetLinkWraps(unittest.TestCase):
    """T1 (fix round 1, reviews A 3 / B N1): the link «Can receive: ≈ 262 080 sat ›» at large text sizes"""

    @classmethod
    def setUpClass(cls):
        jobs = [dict(name='approx', topic='lightning', maps={'lightning': _ln_map(262_080, 236_000)})]
        cls.runs = {}
        for system, langs, units in ((1.3, ('en_UK', 'ru_RU'), ('sat', 'BTC')), (1.5, ('en_UK',), ('sat', 'BTC'))):
            out = run_sheet(jobs, langs=langs, units=units, setting=150, system=system)
            for r in out['runs']:
                cls.runs[(system, r['lang'], r['unit'])] = r['receiveLinkBreak']

    FIGURE = {'sat': '262\u00a0080\u00a0sat', 'BTC': '0.00\u00a0262\u00a0080\u00a0BTC'}

    def check_laid(self, b):
        self.assertEqual(b['lines'], b['twinLines'])   # the twin lays the text out as drawn
        self.assertGreaterEqual(b['lines'], 2)         # the state: the link wraps
        self.assertEqual(b['lines'], len(b['laid']))

    def test_the_sign_stays_with_the_figure(self):
        """«≈ N sat» fits a line: one line holds all of it"""
        for k in ((1.3, 'en_UK', 'sat'), (1.3, 'en_UK', 'BTC'), (1.3, 'ru_RU', 'sat'), (1.3, 'ru_RU', 'BTC'),
                  (1.5, 'en_UK', 'sat')):
            with self.subTest(size=k):
                b = self.runs[k]
                self.check_laid(b)
                self.assertEqual(1, sum(APPROX + self.FIGURE[k[2]] in line for line in b['laid']), b['laid'])

    def test_a_figure_wider_than_the_line_is_never_cut(self):
        """BTC at 150 % x 1.5: «≈ 0.00 262 080 BTC» is wider than a line — the figure with its unit whole on its line,
        «≈» at the end of the line above it"""
        b = self.runs[(1.5, 'en_UK', 'BTC')]
        self.check_laid(b)
        whole = [i for i, line in enumerate(b['laid']) if self.FIGURE['BTC'] in line]
        self.assertEqual(1, len(whole), b['laid'])
        self.assertEqual('\u2248', b['laid'][whole[0] - 1].rstrip()[-1:], b['laid'])


# --- N3: «Wallet balance» and the Channels tab (linter) --------------------------------------------------------------

def _rows_scene():
    recv_row = _enclosing('BalanceDetailsPage.qml', 'GridLayout', 'id: receiveRow')
    ch_row = _enclosing('ChannelsTab.qml', 'ChannelsAmountRow', "title: qsTranslate('Channels', 'You can receive')")
    assert recv_row and ch_row
    return r'''
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
    readonly property var theInvoiceOrNull: null
''' + __import__('tests.qml.test_explain_next_pages', fromlist=['_COMMON'])._COMMON \
        + _component('ChannelsTab.qml', 'ChannelsAmountRow') + r'''
    Item {
        id: root
        readonly property bool _lightning: Daemon.currentWallet !== null && Daemon.currentWallet.isLightning
        anchors.fill: parent
        Column {
            width: 360
            Item {
                id: balanceRecv
                width: 360
                height: 120
''' + recv_row + r'''
            }
            ColumnLayout {
                id: channelsRecv
                x: 16
                width: 328
''' + ch_row + r'''
            }
        }
    }
    function shown(block) {
        var acc = []
        function walk(item) {
            if (!item || item.visible === false)
                return
            if (item.amountText !== undefined && item.sats === true)
                acc.push({ amount: item.amountText })
            else if (item.font !== undefined && typeof item.text === 'string' && item.text.indexOf('EUR') >= 0)
                acc.push({ fiat: item.text })
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++)
                walk(kids[i])
        }
        walk(block)
        return acc
    }
    function measure() { return JSON.stringify({ balance: shown(balanceRecv), channels: shown(channelsRecv) }) }
}
'''


class TestBalanceAndChannelsRows(unittest.TestCase):
    """linter: the rows are cut out of BalanceDetailsPage.qml and ChannelsTab.qml as text"""

    @classmethod
    def setUpClass(cls):
        cls.two = _run('field', _rows_scene(), fx=(True, True), wallets={'a': [673_287, 236_000, True, 262_080]})
        cls.one = _run('field', _rows_scene(), fx=(True, True), wallets={'a': [673_287, 236_000, True, 236_000]})

    def test_m_with_its_sign_and_its_fiat(self):
        """linter"""
        self.assertEqual([], self.two['pythonErrors'])
        for block in ('balance', 'channels'):
            with self.subTest(block=block):
                got = self.two['field'][block]
                self.assertEqual([APPROX + '262 080'], [x['amount'][:2] + spaced(x['amount'][2:]) for x in got
                                                         if 'amount' in x])
                self.assertEqual(['26.21 EUR'], [spaced(x['fiat']) for x in got if 'fiat' in x])

    def test_one_channel_no_sign(self):
        """linter"""
        for block in ('balance', 'channels'):
            with self.subTest(block=block):
                got = self.one['field'][block]
                self.assertEqual(['236 000'], [spaced(x['amount']) for x in got if 'amount' in x])
                self.assertEqual(['23.60 EUR'], [spaced(x['fiat']) for x in got if 'fiat' in x])
