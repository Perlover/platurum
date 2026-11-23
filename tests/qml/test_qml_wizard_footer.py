"""Platurum (BR-126): the bottom bar of the Material 3 wizards («Cancel» and the main button «Next» / «Finish») at the
largest text on a phone.

The scene: the real components_m3/wizard/Wizard.qml (the frame of New wallet, Server and Terms of use) in a window of the
given width, offscreen Qt with the Material style and Roboto, with the stubs of the scene runner of
test_qml_amounts_never_cut (a stub Config gives the "Text size" setting, a stub AppController the phone's font scale); x3
is the brief's 150 % with the phone at 2.0. Only the pairs the app shows:
- Terms of use (`topBarVisible: false`, one page, so the last one): «Cancel» (Wizard|Cancel) and the finish button labelled
  TermsOfUseWizard|Next;
- New wallet and Server (the top bar: no «Cancel» in the bottom bar): the main button alone — «Next» (Wizard|Next) on a
  page before the last, «Finish» (Wizard|Finish) on the last page of New wallet, «Next» (ServerConnectWizard|Next) on the
  last page of Server.
The labels are the translations of the catalogs written here by hand (Electrum's ru_RU catalog for every ru label and
for the ta «Cancel», Platurum's ta_IN.po for the other ta labels); the scene puts them on the buttons as the translator
would.

Each run is one process that opens the wizard at a width and may then resize its window (a rotation, a fold, a split
screen); the cells read its stderr too: a «Binding loop» is a failure (review round 1, P-1: the decision read the main
button's width, whose padding followed the decision).

Behaviour:
- TestFooterAtLargeText (360 dp, x3): the Terms pair — both labels whole, both buttons inside the screen margin, at least
  48 high and wide, not overlapping; en side by side, ru and ta in one column (the main button the full width on top,
  «Cancel» below it, as wide).
- TestFooterAcrossWidths: the Terms pair in en, ru, ta at x3 and x1, every width from 360 to 420 dp, each reached four ways
  (opened at it; opened at 360 or at 420 and resized to it, going back and forth; one dp at a time up from 360 and down
  from 420): the same footer whatever the way, one column exactly where the row of today does not fit (its widths
  measured in a wide window, where it is a row: «Cancel», two spacings of 8 around the spacer, the main button — the
  RowLayout of b6fe8f747), side by side elsewhere, everything inside the margin and whole.
- TestFooterWithTheTopBar (review round 1, P-2): the main button alone (New wallet «Next» and «Finish», Server «Next»)
  — at 360 dp, x3 and x1, in en, ru, ta: inside the screen margin, its label whole; the full width (one column) for the ta
  «Next» at x3, at the right margin elsewhere; and at x3 across the widths of TestFooterAcrossWidths, reached the same
  four ways: the same footer whatever the way, the full width exactly where the button of today (measured in a wide
  window) does not fit beside the spacer and its spacing of 8.
- TestFooterAtDefaultText (360 dp, x1): as before the change — the Terms pair in one row, «Cancel» at the left margin and
  the main button at the right one; the main button alone at the right margin; not stretched.
"""
import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import unittest

from .test_qml_amounts_never_cut import M3, _SCRIPT

X3 = (150, 2.0)
X1 = (100, 1.0)
MARGIN = 16  # m3.screenMargin below 600 dp, by hand
SPACING = 8  # the row's spacing on both sides of the spacer (RowLayout { spacing: m3.space8 } at b6fe8f747), by hand
WIDTHS = list(range(360, 421))
REFERENCE = 680  # a wide window (its margin 24, the M3 margin from 600 dp on) where every pair of this file fits in a row

# the labels, from the catalogs (by hand)
CANCEL = {'en': 'Cancel', 'ru': 'Отмена', 'ta': 'ரத்து'}  # Wizard|Cancel
NEXT = {'en': 'Next', 'ru': 'Далее', 'ta': 'அடுத்து'}  # Wizard|Next = TermsOfUseWizard|Next = ServerConnectWizard|Next
FINISH = {'en': 'Finish', 'ru': 'Готово', 'ta': 'முடி'}  # Wizard|Finish
LANGS = ('en', 'ru', 'ta')


def terms(lang):
    """the footer of Terms of use: «Cancel» and the finish button labelled «Next» (its only page is the last)"""
    return {'labels': [CANCEL[lang], NEXT[lang], NEXT[lang]], 'last': True, 'topBar': False}


def top_bar(lang, which):
    """the footer of New wallet / Server: the main button alone"""
    return {
        'next': {'labels': [CANCEL[lang], NEXT[lang], FINISH[lang]], 'last': False, 'topBar': True},
        'finish': {'labels': [CANCEL[lang], NEXT[lang], FINISH[lang]], 'last': True, 'topBar': True},
        'server': {'labels': [CANCEL[lang], NEXT[lang], NEXT[lang]], 'last': True, 'topBar': True},
    }[which]


_SCENE = r'''
import "wizard"
ApplicationWindow {
    id: app
    width: 360
    height: 760
    visible: true
    property int statusBarHeight: 0
    property int navigationBarHeight: 0
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    function showScreenError() {}
    readonly property var cases: JSON.parse(Daemon.fx.fiatValue(0))

    Wizard {
        id: wizard
        topBarVisible: app.cases.topBar
        canCancel: false
        Component.onCompleted: {
            var b = app.footerButtons()
            b.cancel.text = app.cases.labels[0]
            b.next.text = app.cases.labels[1]
            b.finish.text = app.cases.labels[2]
            wizard.pages.lastpage = app.cases.last
            open()
        }
    }

    // the buttons of the bottom bar by their place in it: «Cancel» (a text button), then the two filled ones, «Next»
    // before «Finish»
    function footerButtons() {
        var found = []
        function walk(item) {
            if (item.variant !== undefined && item.text !== undefined && item.contentItem)
                found.push(item)
            for (var i = 0; i < item.children.length; i++)
                walk(item.children[i])
        }
        walk(wizard.footer)
        var cancel = found.filter(function (b) { return b.variant === 'text' })
        var filled = found.filter(function (b) { return b.variant === 'filled' })
        return { cancel: cancel[0], next: filled[0], finish: filled[1], count: found.length }
    }
    function labelOf(button) {
        var kids = button.contentItem.children
        for (var i = 0; i < kids.length; i++)
            if (kids[i].text !== undefined && kids[i].elide !== undefined)
                return kids[i]
        return null
    }
    TextMetrics { id: natural }
    function boxOf(button) {
        var p = button.mapToItem(null, 0, 0)
        var t = labelOf(button)
        var q = t.mapToItem(null, 0, 0)
        natural.font = t.font
        natural.text = t.text
        return { visible: button.visible, text: t.text, x: p.x, y: p.y, w: button.width, h: button.height,
                 labelX: q.x, labelW: t.width, labelNatural: natural.advanceWidth, truncated: t.truncated }
    }
    function measure() {
        var b = footerButtons()
        return JSON.stringify({ width: app.width, textScale: m3.textScale, count: b.count, cancel: boxOf(b.cancel),
                                main: boxOf(app.cases.last ? b.finish : b.next),
                                other: (app.cases.last ? b.next : b.finish).visible })
    }
}
'''

# the scene runner's script up to the creation of the window, then this driver: for every path (the width the window
# is opened at, then the widths it is resized to) a new window, the footer measured after each step once it has
# settled (three equal measures in a row)
_OPEN = 'w = c.create()\n'
_DRIVER = r'''
def settle(w, least):
    t0 = time.monotonic()
    last, same = None, 0
    while True:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)
        now = w.measure()
        same = same + 1 if now == last else 0
        last = now
        if time.monotonic() - t0 >= least and same >= 3:
            return json.loads(now)
        if time.monotonic() - t0 > 10:
            return dict(json.loads(now), unsettled=True)

result = []
for path in args['paths']:
    w = c.createWithInitialProperties({'width': path[0]})
    if w is None:
        print('JSON ' + json.dumps({'error': c.errorString()}))
        sys.stdout.flush()
        os._exit(0)
    states = [settle(w, 0.4)]
    for width in path[1:]:
        w.setWidth(width)
        states.append(settle(w, 0.03))
    result.append(states)
    w.close()
    w.deleteLater()
    app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
print('JSON ' + json.dumps({'paths': result}))
sys.stdout.flush()
os._exit(0)
'''


def _driver():
    assert _SCRIPT.count(_OPEN) == 1, 'the scene runner of test_qml_amounts_never_cut changed: no single ' + _OPEN
    return _SCRIPT.split(_OPEN)[0] + _DRIVER


_RUNS = {}


def run(case, setting, phone, paths, timeout=600):
    """(the measures per path and step, the lines of the process's stderr that report a binding loop)"""
    key = (json.dumps(case, sort_keys=True), setting, phone, json.dumps(paths))
    if key in _RUNS:
        return _RUNS[key]
    scene = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        scene.write(_SCENE)
        scene.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': setting, 'system': phone, 'amount': '0', 'unit': 'sat', 'ccy': 'EUR', 'ink': False,
                'fiat': json.dumps(case, ensure_ascii=False), 'paths': paths}
        proc = subprocess.run([sys.executable, '-c', _driver(), M3, json.dumps(args), scene.name],
                              capture_output=True, text=True, env=env, timeout=timeout)
    finally:
        os.unlink(scene.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    loops = [x for x in proc.stderr.splitlines() if 'Binding loop' in x]
    _RUNS[key] = (out['paths'], loops)
    return _RUNS[key]


def at(case, setting, phone, width=360):
    """one footer, opened at `width`: (its measure, the binding loops reported)"""
    paths, loops = run(case, setting, phone, [[width]])
    return paths[0][0], loops


def paths():
    """the ways a window reaches each width of WIDTHS: opened at it; opened at 360 / at 420 and resized to it and back,
    width after width; one dp at a time up from 360 and down from 420"""
    there_and_back = lambda start: [start] + [x for w in WIDTHS for x in (w, start)]
    return [[w] for w in WIDTHS] + [there_and_back(360), there_and_back(420), WIDTHS, WIDTHS[::-1]]


def by_width(measured):
    """every measure of a run of paths() grouped by the window's width, with the way it was reached and its step"""
    names = ['opened'] * len(WIDTHS) + ['from 360 and back', 'from 420 and back', 'up from 360', 'down from 420']
    seen = {}
    for name, states in zip(names, measured):
        for i, state in enumerate(states):
            seen.setdefault(state['width'], []).append((name, i, state))
    return seen


class _Footer(unittest.TestCase):

    def assert_whole_inside(self, box, width):
        self.assertTrue(box['visible'], box)
        # the label whole: not elided, as wide as its text (within the half pixel of a layout)
        self.assertFalse(box['truncated'], box)
        self.assertGreaterEqual(box['labelW'] + 0.5, box['labelNatural'], box)
        # the label and the button inside the screen margin
        self.assertGreaterEqual(box['labelX'], MARGIN, box)
        self.assertLessEqual(box['labelX'] + box['labelW'], width - MARGIN, box)
        self.assertGreaterEqual(box['x'], MARGIN, box)
        self.assertLessEqual(box['x'] + box['w'], width - MARGIN, box)
        # tappable
        self.assertGreaterEqual(min(box['w'], box['h']), 48, box)

    def assert_terms_footer(self, out, one_column):
        """the Terms pair laid out: one column (the main button the full width on top, «Cancel» below it, as wide) or
        one row («Cancel» at the left margin, the main button at the right one), both whole and inside the margin"""
        width, cancel, main = out['width'], out['cancel'], out['main']
        self.assertEqual(out['count'], 3, out)  # «Cancel», «Next», «Finish»
        self.assertFalse(out['other'], out)  # one main button at a time
        self.assertNotIn('unsettled', out)
        self.assert_whole_inside(cancel, width)
        self.assert_whole_inside(main, width)
        if one_column:
            self.assertEqual((main['x'], main['w']), (MARGIN, width - 2 * MARGIN), out)
            self.assertEqual((cancel['x'], cancel['w']), (MARGIN, width - 2 * MARGIN), out)
            self.assertGreaterEqual(cancel['y'], main['y'] + main['h'], out)
        else:
            self.assertEqual(cancel['y'], main['y'], out)
            self.assertEqual(cancel['x'], MARGIN, out)
            self.assertEqual(main['x'] + main['w'], width - MARGIN, out)
            self.assertLessEqual(cancel['x'] + cancel['w'], main['x'], out)  # no overlap

    def assert_main_alone(self, out, one_column):
        """the footer of a wizard with the top bar laid out: the main button alone, whole and inside the margin, the
        full width (one column) or at the right margin, not stretched"""
        width, main = out['width'], out['main']
        self.assertNotIn('unsettled', out)
        self.assertFalse(out['cancel']['visible'], out)
        self.assertFalse(out['other'], out)
        self.assert_whole_inside(main, width)
        if one_column:
            self.assertEqual((main['x'], main['w']), (MARGIN, width - 2 * MARGIN), out)
        else:
            self.assertEqual(main['x'] + main['w'], width - MARGIN, out)
            self.assertLess(main['w'], width - 2 * MARGIN, out)

    def assert_the_same_whatever_the_way(self, seen, width):
        states = seen[width]
        self.assertGreaterEqual(len(states), 5, width)
        first = states[0][2]
        for name, step, state in states[1:]:
            self.assertEqual((name, step, state), (name, step, first), width)


class TestFooterAtLargeText(_Footer):

    def test_the_main_button_is_whole_and_inside_the_screen(self):
        for lang in LANGS:
            out, loops = at(terms(lang), *X3)
            with self.subTest(lang=lang):
                self.assertEqual(loops, [])
                self.assertEqual(out['textScale'], 3)
                cancel, main = out['cancel'], out['main']
                self.assertEqual((cancel['text'], main['text']), (CANCEL[lang], NEXT[lang]))
                self.assert_whole_inside(cancel, 360)
                self.assert_whole_inside(main, 360)
                # no overlap: one below the other, or one beside the other
                apart = (cancel['y'] >= main['y'] + main['h'] or main['y'] >= cancel['y'] + cancel['h']
                         or cancel['x'] + cancel['w'] <= main['x'] or main['x'] + main['w'] <= cancel['x'])
                self.assertTrue(apart, out)

    def test_stacked_only_where_the_two_do_not_fit(self):
        # ru and ta do not fit side by side at x3 on 360 dp (the defect of BR-126); en does (the cell prints the widths)
        for lang, one_column in (('en', False), ('ru', True), ('ta', True)):
            out, loops = at(terms(lang), *X3)
            print(lang, 'x3: cancel', out['cancel']['w'], 'main', out['main']['w'],
                  'one column' if one_column else 'side by side')
            with self.subTest(lang=lang):
                self.assertEqual(loops, [])
                self.assert_terms_footer(out, one_column)


class TestFooterAcrossWidths(_Footer):
    """review round 1, P-1: the footer must not depend on the way the window got its width, and the switch must be where
    the row stops fitting"""

    def test_the_same_footer_whatever_the_way_and_one_column_only_where_the_row_does_not_fit(self):
        cases = [(lang, scale) for lang in LANGS for scale in (X3, X1)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(cases)) as pool:
            runs = dict(zip(cases, pool.map(lambda c: run(terms(c[0]), *c[1], paths()), cases)))
            refs = dict(zip(cases, pool.map(lambda c: at(terms(c[0]), *c[1], REFERENCE), cases)))
        for (lang, scale), (measured, loops) in runs.items():
            ref, ref_loops = refs[(lang, scale)]
            with self.subTest(lang=lang, x=scale[0] * scale[1] / 100):
                self.assertEqual(loops + ref_loops, [])
                # the row of today in a wide window: its widths give the narrowest width it fits in
                self.assertNotIn('unsettled', ref)
                self.assertEqual(ref['cancel']['y'], ref['main']['y'], ref)
                self.assertEqual(ref['cancel']['x'], 24, ref)
                self.assertEqual(ref['main']['x'] + ref['main']['w'], REFERENCE - 24, ref)
                self.assertFalse(ref['cancel']['truncated'] or ref['main']['truncated'], ref)
                need = ref['cancel']['w'] + 2 * SPACING + ref['main']['w'] + 2 * MARGIN
                print(lang, 'x%g' % (scale[0] * scale[1] / 100), 'the row fits from', need, 'dp')
                seen = by_width(measured)
                self.assertEqual(sorted(seen), WIDTHS)
                for width in WIDTHS:
                    for name, step, state in seen[width]:
                        self.assert_terms_footer(state, one_column=width < need)
                    self.assert_the_same_whatever_the_way(seen, width)


class TestFooterWithTheTopBar(_Footer):
    """review round 1, P-2: New wallet and Server — no «Cancel» in the bottom bar, the main button alone"""

    def test_the_main_button_alone_is_whole_and_inside_the_margin(self):
        # one column only for the ta «Next» at x3 (the label alone is wider than the row minus a filled button's
        # padding; the cell prints the widths)
        for scale in (X3, X1):
            for lang in LANGS:
                for which in ('next', 'finish', 'server'):
                    out, loops = at(top_bar(lang, which), *scale)
                    main = out['main']
                    one_column = scale == X3 and lang == 'ta' and which in ('next', 'server')
                    print(lang, which, 'x%g' % (scale[0] * scale[1] / 100), 'main', main['w'], main['labelW'])
                    with self.subTest(lang=lang, which=which, x=scale[0] * scale[1] / 100):
                        self.assertEqual(loops, [])
                        self.assertEqual(main['text'], FINISH[lang] if which == 'finish' else NEXT[lang])
                        self.assert_main_alone(out, one_column)

    def test_across_widths_the_same_footer_and_the_full_width_only_where_the_button_does_not_fit(self):
        # every width of WIDTHS reached the ways of paths(), at x3: the footer the same whatever the way, the full
        # width exactly where the main button of today does not fit beside the spacer (its width measured in a wide
        # window, where it stands at the right margin: the spacer, a spacing of 8, the button)
        cases = [(lang, which) for lang in LANGS for which in ('next', 'finish', 'server')]
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(cases)) as pool:
            runs = dict(zip(cases, pool.map(lambda c: run(top_bar(*c), *X3, paths()), cases)))
            refs = dict(zip(cases, pool.map(lambda c: at(top_bar(*c), *X3, REFERENCE), cases)))
        for (lang, which), (measured, loops) in runs.items():
            ref, ref_loops = refs[(lang, which)]
            with self.subTest(lang=lang, which=which):
                self.assertEqual(loops + ref_loops, [])
                self.assertNotIn('unsettled', ref)
                self.assertEqual(ref['main']['x'] + ref['main']['w'], REFERENCE - 24, ref)
                self.assertFalse(ref['main']['truncated'], ref)
                need = SPACING + ref['main']['w'] + 2 * MARGIN
                print(lang, which, 'x3: the button fits beside the spacer from', need, 'dp')
                seen = by_width(measured)
                self.assertEqual(sorted(seen), WIDTHS)
                for width in WIDTHS:
                    for name, step, state in seen[width]:
                        self.assert_main_alone(state, one_column=width < need)
                    self.assert_the_same_whatever_the_way(seen, width)


class TestFooterAtDefaultText(_Footer):

    def test_one_row_cancel_left_main_right(self):
        for lang in LANGS:
            out, loops = at(terms(lang), *X1)
            cancel, main = out['cancel'], out['main']
            with self.subTest(lang=lang, wizard='terms'):
                self.assertEqual(loops, [])
                self.assertEqual(out['textScale'], 1)
                self.assertEqual(cancel['y'], main['y'], out)
                self.assertEqual(cancel['x'], MARGIN, out)
                self.assertEqual(main['x'] + main['w'], 360 - MARGIN, out)
                self.assertFalse(cancel['truncated'] or main['truncated'], out)
                # each as wide as its label needs, not stretched (a text button pads 12 + 12, a filled one 24 + 24)
                self.assertLess(main['w'], (360 - 2 * MARGIN) / 2, out)
            for which in ('next', 'finish', 'server'):
                out, loops = at(top_bar(lang, which), *X1)
                main = out['main']
                with self.subTest(lang=lang, wizard=which):
                    self.assertEqual(loops, [])
                    self.assertEqual(main['x'] + main['w'], 360 - MARGIN, out)
                    self.assertFalse(main['truncated'], out)
                    self.assertLess(main['w'], (360 - 2 * MARGIN) / 2, out)


if __name__ == '__main__':
    unittest.main()
