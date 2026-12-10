"""Platurum (BR-535; the rule of BR-138, track rtl-mirror): in Arabic and Persian the big amount of the REAL InvoicePage
reads "digits, then unit" — "20 000 sat", as in English — before the payment and once paid, on one line and in the
two-line form a large text size falls back to (the unit below the digits).

The scene is the invoice scene of test_explain_next_pages (the real InvoicePage over a REAL QEInvoiceParser and QEWallet,
offscreen Qt in a subprocess with the app's Material style and Roboto, a 360 dp wide window), run with the REAL QEConfig
of a SimpleConfig whose language is the one of the run (ar_SA, fa_IR: QEConfig mirrors the app; en_UK, ru_RU: it does
not), its window carrying the window's two LayoutMirroring lines CUT OUT of main.qml as text (linter part:
explain_money_scene.mirror_from_main_qml), as test_qml_rtl_scenes does.

Where the expected values come from (outside the code under test): the order of the digits and the unit is a literal
rule of the brief (the unit right of the digits on one line; below them in the two-line form); a centred pair that keeps
its order stands where it stands in English, so the Arabic and Persian x of the digits and of the unit equal the English
run's (within 1 px); the run is mirrored or not by its language (the page's own LayoutMirroring.enabled is read back,
so an unmirrored Arabic run cannot pass for a cured one); the line form and the paid state are produced (a 20 000 sat
invoice at 100 % and at 150 %: one line; a 12-bitcoin invoice with millisatoshis at 150 %: two lines; a paid invoice:
the wallet reports it paid) and asserted, never guarded on.
"""
import json
import unittest

from .explain_money_scene import mirror_from_main_qml
from . import test_explain_next_pages as pages

TOL = 1.0
LANGUAGES = ('en_UK', 'ru_RU', 'ar_SA', 'fa_IR')
RTL = {'ar_SA', 'fa_IR'}

# the scene's probe: where the digits and the unit of the hero amount stand, in window coordinates
_GEO = r'''
    function _walk(item, test) {
        if (!item)
            return null
        if (test(item))
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var f = _walk(kids[i], test)
            if (f)
                return f
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return _walk(item.contentItem, test)
        return null
    }
    function _box(it) {
        var p = it.mapToItem(null, 0, 0)
        return { x: p.x, y: p.y, w: it.width, h: it.height, text: '' + it.text, visible: it.visible }
    }
    function amountGeo() {
        // the one-line row (InvoicePage's amountRow: the only item with both `oneLine` and `amountText`), its digits
        // (the StyledText child) and its unit; the two-line form (amountLines: the stacked M3AmountText beside it)
        var row = _walk(page, function (it) { return it.oneLine !== undefined && it.amountText !== undefined })
        var digits = null, unit = null
        for (var i = 0; i < row.children.length; i++) {
            var c = row.children[i]
            if (c.textFormat === Text.StyledText) digits = c
            else if (c.text !== undefined) unit = c
        }
        var lines = null
        for (var j = 0; j < row.parent.children.length; j++)
            if (row.parent.children[j].stacked === true) lines = row.parent.children[j]
        return JSON.stringify({ mirrored: page.LayoutMirroring.enabled, paid: page._paid, oneLine: row.oneLine,
                                rowVisible: row.visible, linesVisible: lines.visible,
                                digits: _box(digits), unit: _box(unit),
                                lineDigits: _box(lines.amountItem), lineUnit: _box(lines.unitItem) })
    }
'''


def _driver():
    d = pages._DRIVER
    for old, new in (
            # the run's language (QEConfig decides the mirroring from it, at its start)
            ("config.BTC_AMOUNTS_DECIMAL_POINT = 0\nqeconfig = QEConfig(config)\n",
             "config.BTC_AMOUNTS_DECIMAL_POINT = 0\nconfig.LOCALIZATION_LANGUAGE = args['language']\n"
             "qeconfig = QEConfig(config)\n"),
            # a paid invoice: the wallet reports it paid (as the driver's `failed` does for a failed one)
            ("            wallet.__dict__.pop('get_invoice_status', None)\n",
             "            wallet.__dict__.pop('get_invoice_status', None)\n"
             "        if job.get('paid'):\n"
             "            from electrum.invoices import PR_PAID\n"
             "            wallet.get_invoice_status = lambda inv: PR_PAID\n"),
            ("        if job.get('state'):",
             "        if job.get('geo'):\n            r['geo'] = json.loads(w.amountGeo())\n        if job.get('state'):")):
        if d.count(old) != 1:
            raise AssertionError('test_explain_next_pages driver changed: %r' % old)
        d = d.replace(old, new)
    return d


def _scene():
    s = pages._INVOICE_SCENE
    old = '    property Item page: null\n'
    if s.count(old) != 1:
        raise AssertionError('test_explain_next_pages invoice scene changed')
    return s.replace(old, mirror_from_main_qml() + '\n' + old + _GEO)


def _run(language, setting, jobs):
    """one process: the invoice scene in `language` at the text size `setting` over `jobs` (as pages._run)"""
    import os
    import shutil
    import subprocess
    import sys
    import tempfile
    tmp = tempfile.mkdtemp(prefix='rtl-invoice-amount-')
    try:
        a = dict(mode='invoice', setting=setting, system=1.0, jobs=jobs, m3=pages.M3, scene=_scene(), tmp=tmp,
                 seed=pages.SEED, language=language)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', _driver(), pages.ROOT, json.dumps(a)], capture_output=True,
                              text=True, env=env, timeout=int(os.environ.get('PAGES_TIMEOUT', '600')), cwd=pages.ROOT)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-5000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'] + '\n' + proc.stderr[-3000:])
    return out


class TestInvoiceHeroAmount(unittest.TestCase):
    """linter part (the window's two LayoutMirroring lines cut out of main.qml as text); the page, its invoice and the
    config are the real ones"""

    @classmethod
    def setUpClass(cls):
        from ..explain_next_helpers import bolt11
        from electrum import constants
        saved = constants.net
        constants.BitcoinTestnet.set_as_network()
        try:
            small = bolt11(amount_msat=20_000_000)            # 20 000 sat
            long_ = bolt11(amount_msat=1_234_567_890_123)     # 12.345 678 90 BTC and 123 msat
        finally:
            constants.net = saved
        cls.geo = {}
        for language in LANGUAGES:
            for setting, jobs in ((100, [dict(name='unpaid', text=small, geo=True),
                                         dict(name='paid', text=small, paid=True, geo=True)]),
                                  (150, [dict(name='unpaid', text=small, geo=True),
                                         dict(name='paid', text=small, paid=True, geo=True),
                                         dict(name='long', text=long_, geo=True),
                                         dict(name='longpaid', text=long_, paid=True, geo=True)])):
                out = _run(language, setting, jobs)
                for j, r in zip(jobs, out['jobs']):
                    cls.geo[(language, setting, j['name'])] = r['geo']
        print('BR-535 geo', json.dumps({'%s/%d/%s' % k: v for k, v in cls.geo.items()}))

    def test_the_runs_are_what_they_say(self):
        """produced, not guarded: mirrored exactly in ar/fa; paid exactly in the paid jobs; one line for 20 000 sat,
        two lines for the long amount at 150 %"""
        for (language, setting, name), g in self.geo.items():
            with self.subTest(language=language, setting=setting, job=name):
                self.assertEqual((language in RTL, name in ('paid', 'longpaid'), not name.startswith('long')),
                                 (g['mirrored'], g['paid'], g['oneLine']))
                self.assertEqual((g['oneLine'], not g['oneLine']), (g['rowVisible'], g['linesVisible']))

    def test_one_line_unit_right_of_the_digits(self):
        """the brief's rule: on one line the unit stands right of the digits (its left edge past their right edge)"""
        for (language, setting, name), g in self.geo.items():
            if not g['oneLine']:
                continue
            with self.subTest(language=language, setting=setting, job=name):
                d, u = g['digits'], g['unit']
                self.assertEqual('sat', u['text'])
                self.assertGreater(u['x'], d['x'])
                self.assertGreaterEqual(u['x'] + TOL, d['x'] + d['w'])

    def test_one_line_stands_where_it_stands_in_english(self):
        """a centred pair that keeps its order: the x of the digits and of the unit in ar, fa (and ru) equal en's"""
        for language in ('ru_RU', 'ar_SA', 'fa_IR'):
            for setting, name in ((100, 'unpaid'), (100, 'paid'), (150, 'unpaid'), (150, 'paid')):
                with self.subTest(language=language, setting=setting, job=name):
                    g, e = self.geo[(language, setting, name)], self.geo[('en_UK', setting, name)]
                    self.assertAlmostEqual(e['digits']['x'], g['digits']['x'], delta=TOL)
                    self.assertAlmostEqual(e['unit']['x'], g['unit']['x'], delta=TOL)

    def test_two_lines_unit_below_the_digits(self):
        """the two-line form: the unit on the line below the digits, both centred on the page as in English"""
        for language in LANGUAGES:
            for name in ('long', 'longpaid'):
                with self.subTest(language=language, job=name):
                    g, e = self.geo[(language, 150, name)], self.geo[('en_UK', 150, name)]
                    d, u = g['lineDigits'], g['lineUnit']
                    self.assertEqual('sat', u['text'])
                    self.assertGreaterEqual(u['y'] + TOL, d['y'] + d['h'])
                    self.assertAlmostEqual(e['lineDigits']['x'], d['x'], delta=TOL)
                    self.assertAlmostEqual(e['lineUnit']['x'], u['x'], delta=TOL)


if __name__ == '__main__':
    unittest.main()
