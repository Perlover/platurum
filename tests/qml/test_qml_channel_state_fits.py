"""Platurum, track app-texts, fix round 1 (review finding 1, BR-214): the channel's state word in the channel list is
never cut and never takes the node's name away, in every shipped language, at every text size the app offers.

The defect it catches (the track's tip 5971e9c58): the state word stood in one RowLayout with the node's name, with no
width limit, no wrap and no elide; a long word (a translation, a larger text size) ran past the right edge of the row
and squeezed the name to nothing.

Behaviour (the real QML file, no product file read as text): TestStateWordInTheList — the real M3ChannelDelegate, one
per word, in a Repeater over a model with the roles the delegate reads (the stand-in rows of the scene runner of
test_qml_amounts_never_cut: the Material style, Roboto, a 360 dp window); the words are every distinct word
platurum_messages.channel_state_text gives for the core's values (STATE_EN of test_qml_app_texts) in English and in
every language of contrib/platurum/locale/po, compiled by the shipped compiler — not a hand list, so the longest word of
every language is among them whichever it is; at the app's text sizes 100 / 125 / 150 % times the phone's font size 1.0
and 1.3. Per word: the state text is whole (not elided), inside the row (the 272 px beside the avatar: 360 - 2 x 16
paddings - 40 avatar - 16 gap, the delegate's literals at 5971e9c58, checked against the delegate's _textWidth; from
x 72 to x 344), not wider than its item, above the line of the channel id; the name keeps at least 2/5 of the row
(108.8 px: the row's own rule puts the word beside the name only while it takes at most half the row, so the name has
at least 272 / 2 - 8 = 128; 2/5 leaves room for rounding and still shows a short alias whole); a word that does not
sit beside the name stands below it and the name has the whole row. The state of the matrix is produced,
not guarded on: the cell asserts that the English words are the brief's and that at the top size words stand below.
At 100 % with the phone at 1.0 the English «Open» row is drawn where the tip 5971e9c58 drew it (literals measured on
that tip).

Linter (reads a product file as text): TestStateWordOnThePage — the State row of ChannelDetailsPage.qml (cut out as
text by test_qml_app_texts._state_row) in a column as wide as the page's content (360 - 2 x 16), every word at 150 %
with the phone at 1.3: the value wraps whole inside the row (M3DetailRow), never elided; the widest word takes more
than one line (the state is produced).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from electrum import i18n

from ..i18n_fixtures import TOOL
from . import test_qml_amounts_never_cut as runner
from .test_qml_app_texts import CATALOG_LANGUAGES, PO_DIR, STATE_EN, _state_row

# the app's text sizes (qeconfig.QEConfig.M3_TEXT_SCALES) times the phone's font size 1.0 and 1.3
SCALES = [(100, 1.0), (125, 1.0), (150, 1.0), (100, 1.3), (125, 1.3), (150, 1.3)]
WINDOW = 360
ROW_LEFT = 16 + 40 + 16       # the delegate's left padding, its avatar, the gap after the avatar
ROW_RIGHT = WINDOW - 16       # the delegate's right padding
TEXT_WIDTH = ROW_RIGHT - ROW_LEFT
NAME_MIN = 0.4 * TEXT_WIDTH
GAP = 8                       # the spacing between the name and a word beside it
NAME, CID = 'Alice', '123x4x1'  # the node alias and the short channel id of the scene's rows (runner.ROLES)


def catalog_words():
    """[(language, core value, word)]: per language (English, then every language of the catalog) the distinct words
    channel_state_text gives for the core's values, through the real loader over the shipped catalog compiled by the
    shipped compiler; the loader is left as it was found"""
    from electrum.gui.qml.platurum_messages import channel_state_text
    saved = (i18n.LOCALE_DIR, i18n.FORK_LOCALE_DIR)
    tmp = tempfile.mkdtemp(prefix='state-fits-')
    words = []
    try:
        empty = os.path.join(tmp, 'empty')
        os.makedirs(empty)
        for lang in ['en_UK'] + CATALOG_LANGUAGES:
            fork = os.path.join(tmp, lang)
            if lang != 'en_UK':
                TOOL.compile_po(os.path.join(PO_DIR, f'{lang}.po'),
                                os.path.join(fork, lang, 'LC_MESSAGES', 'platurum.mo'))
            i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = (fork if lang != 'en_UK' else empty), empty
            i18n.set_language(lang)
            seen = set()
            for code in STATE_EN:
                word = channel_state_text(code)
                if word not in seen:
                    seen.add(word)
                    words.append((lang, code, word))
    finally:
        i18n.LOCALE_DIR, i18n.FORK_LOCALE_DIR = saved
        i18n._language = i18n._get_null_translations()
        i18n._fork_language = i18n._get_null_translations()
        shutil.rmtree(tmp, ignore_errors=True)
    return words


# the scene runner's script with a list model of rows (each a copy of the runner's stand-in row with its own state
# and word), and a measure repeated until two in a row agree (the layout has settled)
_SCRIPT = runner._SCRIPT.replace(
    "Row = type('Row', (QObject,), {name: _role(value) for name, value in ROLES.items()})\n",
    "Row = type('Row', (QObject,), {name: _role(value) for name, value in ROLES.items()})\n" + r'''
from PyQt6.QtCore import QAbstractListModel, QModelIndex, Qt

class StateRows(QAbstractListModel):
    NAMES = sorted(ROLES)
    def __init__(self, rows):
        super().__init__()
        self._rows = [dict(ROLES, **r) for r in rows]
    def rowCount(self, index=QModelIndex()): return len(self._rows)
    def roleNames(self): return {Qt.ItemDataRole.UserRole + i: n.encode() for i, n in enumerate(self.NAMES)}
    def data(self, index, role): return self._rows[index.row()].get(self.NAMES[role - Qt.ItemDataRole.UserRole])
''').replace(
    "ctx.setContextProperty('model', row)\n",
    "ctx.setContextProperty('model', row)\nstate_rows = StateRows(args['rows'])\n"
    "ctx.setContextProperty('StateRows', state_rows)\n").replace(
    "out = json.loads(w.measure())\n", r'''out = json.loads(w.measure())
for _round in range(20):
    t0 = time.monotonic()
    while time.monotonic() - t0 < 0.3:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)
    again = json.loads(w.measure())
    if again == out:
        out['settled'] = True
        break
    out = again
''')
assert _SCRIPT.count('StateRows') == 3 and "out['settled'] = True" in _SCRIPT

_LIST_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 2000
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    Column {
        id: col
        width: parent.width
        Repeater {
            id: rep
            model: StateRows
            delegate: M3ChannelDelegate { width: col.width }
        }
    }
''' + runner._MEASURE + r'''
    function measure() {
        var rows = []
        for (var i = 0; i < rep.count; i++) {
            var d = rep.itemAt(i)
            rows.push({ textWidth: d._textWidth, y: d.mapToItem(app.contentItem, 0, 0).y, texts: boxes(d) })
        }
        return JSON.stringify({ textScale: m3.textScale, rows: rows })
    }
}
'''


def run(qml, setting, system, rows, timeout=600):
    """the scene in its own process, as runner.run_scene, with the rows of the list model"""
    scene = tempfile.NamedTemporaryFile('w', suffix='.qml', delete=False, encoding='utf-8')
    try:
        scene.write(qml)
        scene.close()
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        args = {'setting': setting, 'system': system, 'amount': '150000', 'unit': 'sat', 'fiat': runner.FIAT,
                'ccy': 'EUR', 'ink': False, 'rows': rows}
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, runner.M3, json.dumps(args), scene.name],
                              capture_output=True, text=True, env=env, timeout=timeout)
    finally:
        os.unlink(scene.name)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'])
    return out


def _one(texts, text):
    found = [b for b in texts if b['text'] == text]
    return found[0] if len(found) == 1 else None


def row_faults(word, row):
    """what is wrong with the row of one word (an empty list: nothing)"""
    texts = row['texts']
    state, name, cid = _one(texts, word), _one(texts, NAME), _one(texts, CID)
    if state is None or name is None or cid is None:
        return [('texts not found once', [b['text'] for b in texts])]
    faults = []
    if abs(row['textWidth'] - TEXT_WIDTH) > 0.5:
        faults.append(('row width', row['textWidth']))
    if state['truncated']:
        faults.append(('cut', state['lines']))
    if state['x'] < ROW_LEFT - 0.5 or state['x'] + state['w'] > ROW_RIGHT + 0.5:
        faults.append(('off the row', round(state['x'], 1), round(state['x'] + state['w'], 1)))
    if state['w'] > state['inner'] + 0.5:
        faults.append(('wider than its item', round(state['w'], 1), round(state['inner'], 1)))
    if name['inner'] < NAME_MIN - 0.5:
        faults.append(('name squeezed', round(name['inner'], 1)))
    below = state['y'] >= name['y'] + name['h'] - 0.5
    if below and name['inner'] < TEXT_WIDTH - 0.5:
        faults.append(('below, the name not the whole row', round(name['inner'], 1)))
    if not below and state['x'] < name['x'] + name['inner'] + GAP - 0.5:
        faults.append(('over the name', round(state['x'], 1), round(name['x'] + name['inner'], 1)))
    if state['y'] + state['h'] > cid['y'] + 0.5:
        faults.append(('into the channel id line', round(state['y'] + state['h'], 1), round(cid['y'], 1)))
    return faults


_WORDS = None
_LIST_RUNS = {}


def words():
    global _WORDS
    if _WORDS is None:
        _WORDS = catalog_words()
    return _WORDS


def list_run(setting, system):
    if (setting, system) not in _LIST_RUNS:
        rows = [dict(state=code, state_text=word) for _lang, code, word in words()]
        _LIST_RUNS[(setting, system)] = run(_LIST_SCENE, setting, system, rows)
    return _LIST_RUNS[(setting, system)]


class TestStateWordInTheList(unittest.TestCase):

    def test_the_words_are_of_every_language(self):
        got = words()
        self.assertEqual(['en_UK'] + CATALOG_LANGUAGES, sorted({lang for lang, _c, _w in got},
                                                               key=(['en_UK'] + CATALOG_LANGUAGES).index))
        # the English words are the brief's (decision 4), one per distinct word
        self.assertEqual(sorted(set(STATE_EN.values())), sorted(w for lang, _c, w in got if lang == 'en_UK'))

    def _check(self, setting, system):
        out = list_run(setting, system)
        self.assertIs(True, out.get('settled'), 'the layout did not settle')
        self.assertAlmostEqual(system * setting / 100, out['textScale'])
        got = words()
        self.assertEqual(len(got), len(out['rows']))
        bad = []
        for (lang, code, word), row in zip(got, out['rows']):
            faults = row_faults(word, row)
            if faults:
                bad.append((lang, code, word, faults))
        off = sum(1 for b in bad if any(f[0] == 'off the row' for f in b[3]))
        squeezed = sum(1 for b in bad if any(f[0] == 'name squeezed' for f in b[3]))
        self.assertEqual([], bad, f'{setting} % x {system}: {len(bad)} of {len(got)} words wrong, {off} off the row, '
                                  f'{squeezed} with the name squeezed')
        return out

    def test_100_at_phone_1_0(self):
        self._check(100, 1.0)

    def test_125_at_phone_1_0(self):
        self._check(125, 1.0)

    def test_150_at_phone_1_0(self):
        self._check(150, 1.0)

    def test_100_at_phone_1_3(self):
        self._check(100, 1.3)

    def test_125_at_phone_1_3(self):
        self._check(125, 1.3)

    def test_150_at_phone_1_3(self):
        out = self._check(150, 1.3)
        # the state of the matrix: at the top size some words stand below the name, and the English «Open» beside it
        below = [w for (_l, _c, w), row in zip(words(), out['rows'])
                 if _one(row['texts'], w)['y'] >= _one(row['texts'], NAME)['y'] + _one(row['texts'], NAME)['h'] - 0.5]
        self.assertNotEqual([], below)
        self.assertNotIn('Open', below)

    def test_open_at_100_is_drawn_as_before(self):
        """literals measured on the tip 5971e9c58 (the row before this round): English «Open» at 100 % x 1.0"""
        out = list_run(100, 1.0)
        at = [i for i, (lang, _c, w) in enumerate(words()) if (lang, w) == ('en_UK', 'Open')]
        self.assertEqual(1, len(at))
        row = out['rows'][at[0]]
        state, name = _one(row['texts'], 'Open'), _one(row['texts'], NAME)
        self.assertEqual(OPEN_AT_100, {
            'state': [round(state['x'], 1), round(state['y'] - row['y'], 1), round(state['w'], 1), state['h']],
            'name': [round(name['x'], 1), round(name['y'] - row['y'], 1), round(name['inner'], 1), name['h']]})


# measured on 5971e9c58 (see test_open_at_100_is_drawn_as_before): [x, y in the row, width of the text, height] of
# «Open» and [x, y in the row, width of the item, height] of the name
OPEN_AT_100 = {'state': [310, 12, 33.2, 20], 'name': [72, 12, 230, 24]}


_PAGE_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 2000
    visible: true
    property int statusBarHeight: 0
    property QtObject m3: M3Theme {}
    font.pixelSize: m3.scaled(15)
    Column {
        id: col
        width: parent.width
        Repeater {
            id: rep
            model: %WORDS%
            delegate: ColumnLayout {
                x: 16
                width: 328
                QtObject { id: channeldetails; property string state: modelData.state; property string stateText: modelData.word }
%ROW%
            }
        }
    }
''' + runner._MEASURE + r'''
    function measure() {
        var rows = []
        for (var i = 0; i < rep.count; i++)
            rows.push(boxes(rep.itemAt(i)))
        return JSON.stringify({ textScale: m3.textScale, rows: rows })
    }
}
'''


class TestStateWordOnThePage(unittest.TestCase):
    """linter (the State row is cut out of ChannelDetailsPage.qml as text): every word at 150 % x 1.3 wraps whole
    inside the row, from x 32 (the page's margin 16 + the row's 16) to x 328 (360 - 16 - 16) — the margins of
    ChannelDetailsPage.qml and M3DetailRow.qml at 5971e9c58"""

    def test_every_word_wraps_whole(self):
        got = words()
        model = json.dumps([{'state': code, 'word': word} for _lang, code, word in got], ensure_ascii=False)
        out = run(_PAGE_SCENE.replace('%WORDS%', model).replace('%ROW%', _state_row()), 150, 1.3, [])
        self.assertIs(True, out.get('settled'), 'the layout did not settle')
        self.assertEqual(len(got), len(out['rows']))
        bad, lines = [], []
        for (lang, code, word), texts in zip(got, out['rows']):
            value = _one(texts, word)
            if value is None:
                bad.append((lang, code, word, 'not found once'))
                continue
            lines.append(value['lines'])
            if value['truncated'] or value['x'] < 32 - 0.5 or value['x'] + value['w'] > 328 + 0.5 \
                    or value['w'] > value['inner'] + 0.5:
                bad.append((lang, code, word, value))
        self.assertEqual([], bad)
        self.assertGreater(max(lines), 1)


if __name__ == '__main__':
    unittest.main()
