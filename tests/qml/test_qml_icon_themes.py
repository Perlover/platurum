"""The "Icon theme" setting of the Material 3 GUI (BR-85): two complete icon themes to choose from, with a preview.

The expected values are literals of the brief (the names, the seven preview icons, the default `d`, the colours of an
icon's two parts) or computed here by a second implementation (the day number by Python's `datetime.date`); none is
read from the code under test.

- TestIconThemeConfig: QEConfig.m3IconTheme over a real SimpleConfig — the store. A new config reads `d` and reading
  writes nothing; a pick is stored and saved; a stored text is given as it is and stays stored; a stored value that
  is not a text reads as `d` and stays stored; what the setter refuses.
- TestCompleteSets: the pipeline (contrib/platurum/make_m3_icons.py, called as a module on a temporary tree) decides
  which sets are complete and writes them into the catalogue; a set named `daily` is refused.
- TestShippedThemes: linters (they read product files as text, and say so): the shipped catalogue offers `c` and `d`;
  every offered theme draws every icon name the QML asks for; the default of the setting is the default set; one
  place gives an icon a set of its own, one place writes the setting, nothing assigns the current set.
- scenes (TestThemesOffered, TestStoredWord, TestEveryDay, TestTheDialog, TestTheRowOfSettings): the real M3Theme,
  M3Icon, M3IconThemeDialog and SettingsTab in a subprocess (offscreen platform, Material style, Roboto), on a COPY
  of the Material 3 QML and of the icons whose catalogue the pipeline rebuilt from fixture masters (plain rectangles,
  so every expected pixel is known by hand: set `d` draws a left and a right bar, set `c` a top and a bottom bar,
  set `a` two corner squares). The date of "A new theme every day" comes from the theme's seam `_iconClock`;
  TestEveryDayOnTheProductClock alone leaves the product's own clock in place and computes the date expected with
  Python's calendar and zone data.
  The states of the application (active, inactive under a system dialog, hidden, suspended) are real ones: the
  driver makes the call a platform plugin makes when the system changes the state (the Android one too),
  QWindowSystemInterface::handleApplicationStateChanged, found in Qt's Gui library by its C++ name; the cells assert
  the state the application reached before they read what the theme did.

Fix round 1 (21.11.2026): the day is read again only when the app comes back after it was left (review B, B3/B4);
a one-colour icon follows the theme (B1); the product clock (review A F1); the default theme where it is not the
first one offered (F2); the Settings row with one theme (F3); the ways out of the choice (F5); the Russian of the
layout cells is the catalogue's (F6); the scanner reads the seven icons of the choice (F7). The amber part of an icon
on the light theme is the darker amber of BR-92 (`AMBER` of the icon cells). The network chips of the home tab
(BR-91) are in test_qml_home_chips.py, on this file's driver.
"""
import datetime
import json
import os
import re
import shutil
import tempfile
import unittest
import zoneinfo

from electrum import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig

from . import test_qml_icons as icon_cells
from .qt_util import QETestCase, QEventReceiver, qt_test

ROOT = icon_cells.ROOT
M3 = icon_cells.M3
ICONS = icon_cells.ICONS
PRIMARY = icon_cells.PRIMARY
AMBER = icon_cells.AMBER

# the brief, acceptance 2: the four navigation tabs, then Receive, Send and Lightning
SEVEN = ['account_balance_wallet', 'hub', 'history', 'settings', 'south_west', 'north_east', 'bolt']
# the brief, acceptance 9 (and BR-85): the names of the four themes by the set that draws each, in the order offered
NAMES = [['d', 'Amber strand'], ['c', 'Woven line'], ['a', 'Ribbon'], ['b', 'Solid silhouette']]
DAILY = 'A new theme every day'
DAILY_SUPPORTING = 'Each day the icons are drawn in another of these themes.'
KEY = 'qml_m3_icon_theme'

# ------------------------------------------------------------------------------------------------- the store
class TestIconThemeConfig(QETestCase):
    """QEConfig.m3IconTheme over a real SimpleConfig: the store of the setting (what a stored word means is decided
    by the theme: the scenes below)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._saved_instance = QEConfig.instance  # (a singleton: the one another module made is given back)

    @classmethod
    def tearDownClass(cls):
        QEConfig.instance = cls._saved_instance
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self._base = tempfile.mkdtemp(prefix='electrum-unittest-base-')
        self.addCleanup(shutil.rmtree, self._base)
        self._path = os.path.join(self._base, 'electrum')
        self._config = SimpleConfig({'electrum_path': self._path})
        QEConfig.instance = None
        self.q = QEConfig(self._config)

    def tearDown(self):
        self.q = None
        QEConfig.instance = None
        super().tearDown()

    def _on_disk(self):
        """the user's config file as it is on the disk: {} when there is none"""
        path = os.path.join(self._path, 'config')
        if not os.path.exists(path):
            return {}
        with open(path, encoding='utf-8') as f:
            return json.load(f)

    @qt_test
    def test_a_new_config_reads_d_and_reading_writes_nothing(self):
        self.assertEqual(self.q.m3IconTheme, 'd')
        self.assertEqual(self.q.m3IconTheme, 'd')
        self.assertEqual(self._config.is_set(KEY), False)
        self.assertEqual(KEY in self._on_disk(), False)

    @qt_test
    def test_a_pick_is_stored_and_saved(self):
        # (no subTest here: a subTest failure inside the Qt thread of qt_test hangs the run)
        for pick in ('c', 'daily', 'd', 'a'):
            self.q.m3IconTheme = pick
            self.assertEqual(self.q.m3IconTheme, pick, f'pick {pick}')
            self.assertEqual(self._on_disk().get(KEY), pick, f'pick {pick} on disk')
            self.assertEqual(SimpleConfig({'electrum_path': self._path}).get(KEY), pick, f'pick {pick} read again')

    @qt_test
    def test_a_change_signals_once_the_same_value_not_at_all(self):
        receiver = QEventReceiver(self.q.m3IconThemeChanged)
        self.q.m3IconTheme = 'c'
        self.assertEqual(len(receiver.receivedForSignal(self.q.m3IconThemeChanged)), 1)
        self.q.m3IconTheme = 'c'
        self.assertEqual(len(receiver.receivedForSignal(self.q.m3IconThemeChanged)), 1)
        self.q.m3IconTheme = 'daily'
        self.assertEqual(len(receiver.receivedForSignal(self.q.m3IconThemeChanged)), 2)

    @qt_test
    def test_the_first_pick_of_the_default_is_stored_without_a_signal(self):
        receiver = QEventReceiver(self.q.m3IconThemeChanged)
        self.q.m3IconTheme = 'd'
        self.assertEqual(self._on_disk().get(KEY), 'd')
        self.assertEqual(len(receiver.receivedForSignal(self.q.m3IconThemeChanged)), 0)

    @qt_test
    def test_a_stored_text_is_given_as_it_is_and_stays_stored(self):
        # a word no theme has (hand-edited, or the theme of a newer build): the store does not judge it, and no
        # read rewrites it
        self._config.set_key(KEY, 'zebra')
        self.assertEqual(self.q.m3IconTheme, 'zebra')
        self.assertEqual(self.q.m3IconTheme, 'zebra')
        self.assertEqual(self._on_disk().get(KEY), 'zebra')

    @qt_test
    def test_a_stored_value_that_is_not_a_text_reads_as_d_and_stays_stored(self):
        for stored in (5, 1.5, True, ['c'], {'c': 1}):
            self._config.set_key(KEY, stored)
            self.assertEqual(self.q.m3IconTheme, 'd', f'stored {stored!r}')
            self.assertEqual(self._on_disk().get(KEY), stored, f'stored {stored!r} on disk')

    @qt_test
    def test_a_pick_replaces_a_stored_value_that_is_not_a_text(self):
        self._config.set_key(KEY, ['c'])
        receiver = QEventReceiver(self.q.m3IconThemeChanged)
        self.q.m3IconTheme = 'd'     # it read as `d` already: stored, and no change to signal
        self.assertEqual(self._on_disk().get(KEY), 'd')
        self.assertEqual(len(receiver.receivedForSignal(self.q.m3IconThemeChanged)), 0)

    @qt_test
    def test_what_is_not_the_name_of_a_theme_is_refused(self):
        self.q.m3IconTheme = 'c'
        receiver = QEventReceiver(self.q.m3IconThemeChanged)
        for value in ('', 'Woven line', 'c d', 'C', '9c', 'c-d', 'c\n', 5, True, ['c'], None):
            self.q.m3IconTheme = value
            self.assertEqual(self.q.m3IconTheme, 'c', f'written {value!r}')
            self.assertEqual(self._on_disk().get(KEY), 'c', f'written {value!r} on disk')
        self.assertEqual(len(receiver.receivedForSignal(self.q.m3IconThemeChanged)), 0)


# ------------------------------------------------------------------------------------------- the complete sets
GOOD = icon_cells.GOOD


class TestCompleteSets(unittest.TestCase):
    """The pipeline decides which sets are complete — those that draw every name the default set draws — and writes
    them into the catalogue (called as a module, on a temporary tree)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='icon-themes-pipeline-')
        self.addCleanup(shutil.rmtree, self.tmp)
        self.masters = os.path.join(self.tmp, 'masters')
        self.icons = os.path.join(self.tmp, 'icons')
        self.catalogue = os.path.join(self.tmp, 'M3IconCatalogue.qml')
        os.makedirs(self.icons)
        os.makedirs(self.masters)

    def _masters(self, sets):
        for set_name, names in sets.items():
            os.makedirs(os.path.join(self.masters, set_name))
            for name in names:
                with open(os.path.join(self.masters, set_name, name + '.svg'), 'w', encoding='utf-8') as f:
                    f.write(GOOD)

    def _complete_line(self):
        icon_cells._pipeline().run(self.masters, self.icons, self.catalogue)
        with open(self.catalogue, encoding='utf-8') as f:
            lines = [line for line in f.read().split('\n') if 'property var completeSets' in line]
        self.assertEqual(len(lines), 1)
        return lines[0]

    def test_a_set_is_complete_when_it_draws_every_name_of_the_default_set(self):
        # `c` draws more than the default set, `x` the same names, `b` lacks one, `e` draws another name instead
        self._masters({'d': ['alpha', 'beta'], 'c': ['alpha', 'beta', 'gamma'], 'x': ['beta', 'alpha'], 'b': ['alpha'],
                       'e': ['alpha', 'gamma']})
        self.assertEqual(self._complete_line(), "    readonly property var completeSets: ['c', 'd', 'x']")

    def test_without_the_default_set_no_set_is_complete(self):
        self._masters({'c': ['alpha', 'beta'], 'other': ['alpha']})
        self.assertEqual(self._complete_line(), "    readonly property var completeSets: []")

    def test_a_set_named_as_the_word_of_the_setting_is_refused_and_nothing_is_written(self):
        self._masters({'d': ['alpha'], 'daily': ['alpha']})
        mod = icon_cells._pipeline()
        with self.assertRaises(mod.FormatError) as raised:
            mod.run(self.masters, self.icons, self.catalogue)
        self.assertEqual(str(raised.exception),
                         'daily/: "daily" is a word of the "Icon theme" setting, not the name of a set')
        self.assertEqual((os.listdir(self.icons), os.path.exists(self.catalogue)), ([], False))


# ------------------------------------------------------------------------------------------------- linters
def _shipped_complete_sets():
    with open(icon_cells.CATALOGUE, encoding='utf-8') as f:
        text = f.read()
    (line,) = [x for x in text.split('\n') if 'property var completeSets' in x]
    return re.findall(r"'(\w+)'", line.split(':', 1)[1])


class TestShippedThemes(unittest.TestCase):
    """linter: the catalogue, the masters and the QML of the tree, read as text."""

    def test_the_shipped_catalogue_offers_c_and_d(self):
        """linter"""
        self.assertEqual(_shipped_complete_sets(), ['c', 'd'])
        self.assertEqual(sorted(os.listdir(icon_cells.MASTERS)), ['c', 'd'])

    def test_every_offered_theme_draws_every_name_the_qml_asks_for(self):
        """linter: "complete" in the pipeline means every name of the default set; this ties it to every name the
        app asks for (the scanner of the icon cells reads the QML, the catalogue is read as text)"""
        used = icon_cells.used_icon_names()
        asked = set(used)
        # the seven icons of the choice of the theme are among them, read where the dialog names them
        dialog = 'electrum/gui/qml/components_m3/controls/M3IconThemeDialog.qml'
        self.assertEqual(sorted(name for name, places in used.items()
                                if any(place.startswith(dialog + ':') for place in places)), sorted(SEVEN))
        _default, sets, _png = icon_cells.catalogue()
        named = [value for value, _name in NAMES]
        offered = [s for s in _shipped_complete_sets() if s in named]
        self.assertEqual(offered, ['c', 'd'])
        self.assertEqual({s: sorted(asked - sets[s]) for s in offered}, {'c': [], 'd': []})
        print('icon names the QML asks for:', len(asked))
        self.assertGreater(len(asked), 0)  # (the scan found its names at all; their number is printed, not asserted)

    def test_the_default_of_the_setting_is_the_default_set(self):
        """linter: the default theme is written in two places (the ConfigVar and the pipeline); they agree, and it
        is `d` (the brief, acceptance 5)"""
        default, _sets, _png = icon_cells.catalogue()
        self.assertEqual((SimpleConfig.GUI_QML_M3_ICON_THEME.get_default_value(), default), ('d', 'd'))
        self.assertEqual(SimpleConfig.GUI_QML_M3_ICON_THEME.key(), 'qml_m3_icon_theme')

    def test_one_place_gives_an_icon_a_set_one_writes_the_setting_and_none_assigns_the_current_set(self):
        """linter"""
        gives, writes, assigns, inner = [], [], [], set()
        for path in icon_cells._qml_files():
            code = icon_cells._code(path)
            rel = icon_cells._rel(path)
            if path != icon_cells.ICON:
                for _type, line, props in icon_cells._blocks(code, ['M3Icon']):
                    if 'iconSet' in props:
                        gives.append(rel)
            for m in re.finditer(r'\bm3IconTheme\s*=[^=]', code):
                writes.append(rel)
            # an assignment to the theme's set or to what the set is derived from (a comparison is not one)
            for m in re.finditer(r'\.\s*(?:iconSet|iconTheme|iconThemes|iconThemeNames|completeSets)\s*=[^=]', code):
                assigns.append('%s:%d' % (rel, code.count('\n', 0, m.start()) + 1))
            # the day, the clock and the mark "the app was left" of "A new theme every day" are the theme's own: no
            # other file names them
            if re.search(r'\b_icon(?:Day|Clock|AppLeft)\b', code):
                inner.add(rel)
        self.assertEqual(gives, ['electrum/gui/qml/components_m3/controls/M3IconThemeDialog.qml'])
        self.assertEqual(writes, ['electrum/gui/qml/components_m3/SettingsTab.qml'])
        self.assertEqual(assigns, [])
        self.assertEqual(inner, {'electrum/gui/qml/components_m3/M3Theme.qml'})

    def test_the_russian_of_the_layout_cells_is_the_one_of_the_catalogue(self):
        """linter: the Russian texts the dialog cells lay out (RUSSIAN) are the ones of the shipped catalogue, read
        as text"""
        with open(os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po', 'ru_RU.po'), encoding='utf-8') as f:
            entries = dict(((context, source), text) for context, source, text in re.findall(
                r'^msgctxt "(\w+)\|"\nmsgid "(.*)"\nmsgstr "(.*)"$', f.read(), re.M))
        shipped = {'title': entries[('SettingsTab', 'Icon theme')],
                   'model': _model([['d', entries[('M3Theme', 'Amber strand')]],
                                    ['c', entries[('M3Theme', 'Woven line')]]],
                                   entries[('SettingsTab', DAILY)], entries[('SettingsTab', DAILY_SUPPORTING)])}
        self.assertEqual(shipped, RUSSIAN)

    def test_the_stored_key_is_named_by_the_config_and_its_bridge_alone(self):
        """linter: no other Python file of the app reads or writes the key"""
        named, read = set(), 0
        for root, _dirs, files in os.walk(os.path.join(ROOT, 'electrum')):
            for f in files:
                if f.endswith('.py'):
                    read += 1
                    with open(os.path.join(root, f), encoding='utf-8') as source:
                        text = source.read()
                    if 'qml_m3_icon_theme' in text or 'GUI_QML_M3_ICON_THEME' in text or 'm3IconTheme' in text:
                        named.add(icon_cells._rel(os.path.join(root, f)))
        self.assertEqual(named, {'electrum/simple_config.py', 'electrum/gui/qml/qeconfig.py'})
        print('Python files read:', read)
        self.assertGreater(read, 0)  # (the walk found its files at all; their number is printed, not asserted)


# ------------------------------------------------------------------------------------------------------- scenes
LEFT_RIGHT, TOP_BOTTOM, CORNERS = icon_cells.LEFT_RIGHT, icon_cells.TOP_BOTTOM, icon_cells.CORNERS
_DRAWN = SEVEN + ['fx_two']


def _whole(drawing):
    return dict.fromkeys(_DRAWN, drawing)


# as the product today: two complete named sets, and a set that is not complete
TWO = {'d': _whole(LEFT_RIGHT), 'c': _whole(TOP_BOTTOM), 'alt': {'fx_two': CORNERS}}
# `a` complete too; `b` lacks one drawing; `zz` is complete and has no name
THREE = {'d': _whole(LEFT_RIGHT), 'c': _whole(TOP_BOTTOM), 'a': _whole(CORNERS),
         'b': {name: LEFT_RIGHT for name in _DRAWN if name != 'bolt'}, 'zz': _whole(TOP_BOTTOM),
         'alt': {'fx_two': CORNERS}}
# the default set alone is complete
ONE = {'d': _whole(LEFT_RIGHT), 'alt': {'fx_two': CORNERS}}

BG = '#e0e0e0'
INK = icon_cells.INK  # the one colour the scenes give their one-colour icon
POINTS = icon_cells.POINTS
# what the application does when the user leaves it and comes back, as Android tells it: the activity is paused
# (inactive), stopped (suspended), and active again
AWAY_AND_BACK = ['inactive', 'suspended', 'active']
_STATE = {name: 'ApplicationState.Application' + name.capitalize()
          for name in ('inactive', 'hidden', 'suspended', 'active')}


def _reached(states):
    """what the step `states` answers when the application went through these states"""
    return [_STATE[name] for name in states]


def _look(_theme, set_name):
    """What stands at the points (left, right, top, bottom, top_left, bottom_right) of an icon of a fixture set, by
    hand: its base part, its amber part, or nothing (the ground of the place)."""
    b, a, g = 'base', 'amber', 'ground'
    return {'d': (b, a, g, g, b, a), 'c': (g, g, b, a, b, a), 'a': (g, g, g, g, b, a)}[set_name]


def _seen(points, ground, theme='light'):
    """The same six points as read from the screen: 'base' for the theme's primary, 'amber' for the amber of the
    icons, 'ink' for the one colour of the scenes' one-colour icon, 'ground' for the ground of the place; any other
    colour as it is. A colour may be one or two levels off in a channel: at density 1 Qt draws the inside of a shape
    of a 24 px drawing a trace less than opaque."""
    def close(a, b):
        return all(abs(int(a[i:i + 2], 16) - int(b[i:i + 2], 16)) <= 2 for i in (1, 3, 5))

    def part(colour):
        for name, wanted in (('base', PRIMARY[theme]), ('amber', AMBER[theme]), ('ink', INK), ('ground', ground)):
            if colour is not None and close(colour, wanted):
                return name
        return colour
    return tuple(part(points[k]) for k in ('left', 'right', 'top', 'bottom', 'top_left', 'bottom_right'))


_DRIVER = r'''
import json, os, sys, time
sys.path.insert(0, sys.argv[4])
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSignal, pyqtSlot, qInstallMessageHandler
from PyQt6.QtGui import QGuiApplication, QColor, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from PyQt6.QtQuick import QQuickWindow

m3dir, scene, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])


class Dummy(QObject):
    pass


class BareConfig(QObject):  # as the Config stubs of the other cell files: no icon theme at all
    m3TextScaleChanged = pyqtSignal()
    @pyqtProperty(str, constant=True)
    def m3Theme(self): return args.get('theme', 'light')
    @pyqtProperty(int, notify=m3TextScaleChanged)
    def m3TextScale(self): return args.get('setting', 100)


class Config(BareConfig):
    m3IconThemeChanged = pyqtSignal()
    def __init__(self):
        super().__init__()
        self._icon_theme = args.get('stored', 'd')
    @pyqtProperty(str, notify=m3IconThemeChanged)
    def m3IconTheme(self): return self._icon_theme
    @m3IconTheme.setter
    def m3IconTheme(self, value):
        if value != self._icon_theme:
            self._icon_theme = value
            self.m3IconThemeChanged.emit()
    # (what the home tab reads besides)
    @pyqtProperty(str, constant=True)
    def baseUnit(self): return 'sat'
    @pyqtProperty(bool, constant=True)
    def useGossip(self): return args.get('home', {}).get('gossip', False)


# What the home tab reads besides the config (the scenes of test_qml_home_chips.py give `home`): no wallet is open,
# and the network is in the state the cell gives.
class Fx(QObject):
    enabledUpdated = pyqtSignal()
    quotesUpdated = pyqtSignal()
    @pyqtProperty(bool, constant=True)
    def enabled(self): return False
    @pyqtProperty(str, constant=True)
    def fiatCurrency(self): return 'EUR'


class Daemon(QObject):
    walletLoaded = pyqtSignal()
    def __init__(self):
        super().__init__()
        self._fx = Fx()
    @pyqtProperty(QObject, constant=True)
    def currentWallet(self): return None
    @pyqtProperty(QObject, constant=True)
    def fx(self): return self._fx


class Network(QObject):
    @pyqtProperty(bool, constant=True)
    def isConnected(self): return args['home']['connected']
    @pyqtProperty(str, constant=True)
    def serverStatus(self): return 'Connected' if args['home']['connected'] else 'Disconnected'
    @pyqtProperty(int, constant=True)
    def gossipSyncProgress(self): return args['home']['progress']
    @pyqtProperty(int, constant=True)
    def chaintips(self): return args['home']['tips']
    @pyqtProperty('QVariantMap', constant=True)
    def proxy(self): return {'enabled': args['home']['proxy']}
    @pyqtProperty(str, constant=True)
    def networkName(self): return 'regtest'
    @pyqtProperty(bool, constant=True)
    def isTestNet(self): return args['home']['testnet']
    @pyqtProperty(bool, constant=True)
    def isLagging(self): return args['home']['lagging']


class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return args.get('phone', 1.0)
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False
    @pyqtSlot(str, result=bool)
    def isPluginEnabled(self, _name): return False


app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
kind = args.get('config', 'stub')
if kind == 'real':  # the real QEConfig over a real SimpleConfig in a directory of the cell
    from electrum.simple_config import SimpleConfig
    from electrum.gui.qml.qeconfig import QEConfig
    sc = SimpleConfig({'electrum_path': args['path']})
    if 'stored' in args:
        sc.set_key('qml_m3_icon_theme', args['stored'], save=True)  # left by a hand, or by another build
    if 'theme' in args:
        sc.set_key('qml_m3_theme', args['theme'], save=True)
    config = QEConfig(sc)
else:
    config = BareConfig() if kind == 'bare' else Config()
engine = QQmlEngine()
warnings = []  # everything Qt and the QML say
qInstallMessageHandler(lambda _type, _context, text: warnings.append(text))
controller = AppController()
ctx = engine.rootContext()
ctx.setContextProperty('Config', config)
ctx.setContextProperty('AppController', controller)
home = [Daemon(), Network()] if 'home' in args else []
for o in home:
    ctx.setContextProperty(type(o).__name__, o)
ctx.setContextProperty('SCENE_JSON', json.dumps(args.get('scene', {})))
qml = ('import QtQuick\nimport QtQuick.Controls\nimport QtQuick.Controls.Material\nimport QtQuick.Layouts\n'
       'import QtTest\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString())
       + open(scene, encoding='utf-8').read())
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))


def settle(seconds=0.4):
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)


def with_points(node, img, k):
    """every {'at': [x, y, size]} of the answer gets the colours of the screen at the points of the cells"""
    if isinstance(node, list):
        for x in node:
            with_points(x, img, k)
    elif isinstance(node, dict):
        if 'at' in node:
            x0, y0, size = node['at']
            node['points'] = {}
            for name, (px, py) in args['points'].items():
                x, y = int((x0 + px * size / 24) * k + k / 2), int((y0 + py * size / 24) * k + k / 2)
                inside = 0 <= x < img.width() and 0 <= y < img.height()
                node['points'][name] = QColor(img.pixel(x, y)).name() if inside else None
        for x in node.values():
            with_points(x, img, k)


# The states of the application, made as the system makes them: the call of a platform plugin (the Android one too)
# when the system changes the state, with synchronous delivery, so the application is in the state at return.
# The function is not in PyQt: it is found in Qt's Gui library by its C++ name. A Qt without that name ends the
# driver here, and the cell fails (it is not skipped).
STATES = {'suspended': 0, 'hidden': 1, 'inactive': 2, 'active': 4}  # Qt::ApplicationState
_state_call = []


def set_app_state(name):
    if not _state_call:
        import ctypes, glob
        import PyQt6
        lib = None
        own = sorted(glob.glob(os.path.join(os.path.dirname(PyQt6.__file__), 'Qt6', 'lib', 'libQt6Gui.so*')))
        for path in own + ['libQt6Gui.so.6']:
            try:
                lib = ctypes.CDLL(path)
                break
            except OSError:
                continue
        if lib is None:
            raise SystemExit('the Gui library of Qt was not found')
        call = getattr(lib, '_ZN22QWindowSystemInterface29handleApplicationStateChanged'
                            'INS_19SynchronousDeliveryEEEvN2Qt16ApplicationStateEb')
        call.argtypes = [ctypes.c_int, ctypes.c_bool]
        call.restype = None
        _state_call.append(call)
    _state_call[0](STATES[name], False)
    return str(app.applicationState())


before_the_scene = [set_app_state(name) for name in args.get('states_before', [])]  # (no event is processed here)
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}), flush=True)
    os._exit(0)


def step(op, arg):
    if op == 'call':        # a function of the scene: its answer is JSON
        answer = json.loads(getattr(w, arg[0])(*arg[1:]))
        if '"at"' in json.dumps(answer):
            settle(0.2)
            with_points(answer, w.grabWindow(), w.devicePixelRatio())
        return answer
    if op == 'settle':
        return settle(arg)
    if op == 'stored':      # the setting changes, as the pick of the Settings row changes it
        config.m3IconTheme = arg
        return settle()
    if op == 'states':      # the application goes through these states; the answer: the state it was in after each
        reached = [set_app_state(name) for name in arg]
        settle(0.1)
        return reached
    if op == 'app_state':
        return str(app.applicationState())
    if op == 'on_disk':     # the user's config file, as it is on the disk
        path = os.path.join(args['path'], 'config')
        if not os.path.exists(path):
            return {'file': False, 'has_key': False, 'value': None}
        with open(path, encoding='utf-8') as f:
            stored = json.load(f)
        return {'file': True, 'has_key': 'qml_m3_icon_theme' in stored, 'value': stored.get('qml_m3_icon_theme')}
    if op == 'said':        # what Qt and the QML said since the scene was made, without the lines a filter names
        return [x for x in warnings if not any(skip in x for skip in arg)]
    raise SystemExit('unknown step ' + op)


out = {'density': w.devicePixelRatio(), 'before_the_scene': before_the_scene,
       'results': [step(op, arg) for op, arg in args['steps']]}
print('JSON ' + json.dumps(out), flush=True)
os._exit(0)
'''


def _fixture(tmp, sets, default_set='d'):
    """Under `tmp`: a copy of the Material 3 QML and of the icons, the catalogue and the layers rebuilt by the
    pipeline from the fixture sets, with `default_set` as the pipeline's default set. Returns the directory of the
    copied QML."""
    m3 = os.path.join(tmp, 'electrum', 'gui', 'qml', 'components_m3')
    icons = os.path.join(tmp, 'electrum', 'gui', 'icons', 'm3')
    shutil.copytree(M3, m3)
    shutil.copytree(ICONS, icons)
    shutil.copytree(os.path.join(ROOT, 'electrum', 'gui', 'fonts'), os.path.join(tmp, 'electrum', 'gui', 'fonts'))
    masters = os.path.join(tmp, 'masters')
    for s, drawings in sets.items():
        os.makedirs(os.path.join(masters, s))
        for name, text in drawings.items():
            with open(os.path.join(masters, s, name + '.svg'), 'w', encoding='utf-8') as f:
                f.write(text)
    icon_cells._pipeline().run(masters, icons, os.path.join(m3, 'M3IconCatalogue.qml'), default_set=default_set)
    return m3


class _Scenes(unittest.TestCase):
    SETS = TWO
    DEFAULT_SET = 'd'
    SCENE = ''

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='icon-themes-scene-')
        cls.addClassCleanup(shutil.rmtree, cls.tmp)
        cls.m3 = _fixture(cls.tmp, cls.SETS, cls.DEFAULT_SET)
        cls.scene = os.path.join(cls.tmp, 'scene.qml')
        with open(cls.scene, 'w', encoding='utf-8') as f:
            f.write(cls.SCENE.replace('%BG%', BG).replace('%INK%', INK))

    @classmethod
    def play(cls, steps, density='1', tz='UTC', settled=True, **args):
        """runs the scene and the steps; returns the answers of the steps. The scene is left to settle before the
        first step (the window is shown and the application becomes active) unless `settled` is False."""
        first = [['settle', 0.4]] if settled else []
        args = dict(args, steps=first + steps, points=POINTS)
        out, _err = icon_cells._subprocess(_DRIVER, [cls.m3, cls.scene, json.dumps(args), ROOT],
                                           env={'QT_SCALE_FACTOR': density, 'TZ': tz})
        if 'error' in out:
            raise AssertionError('scene did not load: ' + out['error'])
        if out['before_the_scene'] != _reached(args.get('states_before', [])):
            raise AssertionError('the application was not in the states asked before the scene was made: %r'
                                 % out['before_the_scene'])
        return out['results'][len(first):]


# a theme, an icon of the current set, and the date the cell gives (mutated in place, so that no binding sees it move)
_THEME_SCENE = r"""
ApplicationWindow {
    id: app
    width: 360
    height: 120
    visible: true
    color: '%BG%'
    property var given: JSON.parse(SCENE_JSON)
    property var clock: ({ ms: given.clock !== undefined ? given.clock : 0 })
    property QtObject m3: M3Theme { _iconClock: function() { return new Date(app.clock.ms) } }
    Material.theme: m3.dark ? Material.Dark : Material.Light

    M3Icon { id: probe; x: 8; y: 8; iconName: 'fx_two' }
    // an icon the place gives a set: a complete one that is not the current one, one that is not complete (the
    // name it lacks comes from the default set), and one that does not exist
    M3Icon { id: ownC; x: 48; y: 8; iconName: 'fx_two'; iconSet: 'c' }
    M3Icon { id: ownAlt; x: 88; y: 8; iconName: 'hub'; iconSet: 'alt' }
    M3Icon { id: ownNowhere; x: 128; y: 8; iconName: 'fx_two'; iconSet: 'nowhere' }
    // an icon the place draws in one colour (as a filled button, a toned chip, a card do)
    M3Icon { id: oneColour; x: 168; y: 8; iconName: 'fx_two'; mono: true; color: '%INK%' }
    // every change of the set the icon is drawn from, after it was made
    property var history: []
    Connections {
        target: probe
        function onDrawnSetChanged() { app.history.push(probe.drawnSet) }
    }

    function setClock(ms) { clock.ms = ms; return 'null' }
    function assignSet(name) {
        try { m3.iconSet = name } catch (e) { return JSON.stringify('' + e) }
        return JSON.stringify('assigned')
    }
    function icon(item) {
        return { set: item.drawnSet, form: item.form, two: item.twoColour, at: [item.x, item.y, item.size] }
    }
    function read() {
        return JSON.stringify({
            iconTheme: m3.iconTheme, iconSet: m3.iconSet, daily: m3.iconThemeDaily,
            dailyOffered: m3.iconThemeDailyOffered,
            offered: m3.iconThemes.map(function(t) { return [t.value, t.text] }),
            names: m3.iconThemeNames.map(function(t) { return [t.value, t.text] }),
            history: history.slice(), probe: icon(probe), ownC: icon(ownC), ownAlt: icon(ownAlt),
            ownNowhere: icon(ownNowhere), oneColour: icon(oneColour) })
    }
}
"""
# the same scene on the PRODUCT's clock: the theme is made without the seam
_SEAM = ' _iconClock: function() { return new Date(app.clock.ms) } '
assert _THEME_SCENE.count('M3Theme {' + _SEAM + '}') == 1
_PRODUCT_CLOCK_SCENE = _THEME_SCENE.replace('M3Theme {' + _SEAM + '}', 'M3Theme {}')


class TestThemesOffered(_Scenes):
    """Which themes there are: the four named ones whose set is complete, in the order of the names."""
    SETS = THREE
    SCENE = _THEME_SCENE

    def test_the_named_themes_with_a_complete_set_are_offered_in_the_order_of_the_names(self):
        (state,) = self.play([['call', ['read']]])
        self.assertEqual(state['names'], NAMES)
        # `b` lacks a drawing, `zz` has no name, `alt` is not complete: none of them is offered
        self.assertEqual(state['offered'], [['d', 'Amber strand'], ['c', 'Woven line'], ['a', 'Ribbon']])
        self.assertEqual((state['daily'], state['dailyOffered']), ('daily', True))

    def test_what_a_stored_word_means(self):
        # (stored word, the setting as read, the set drawn); the daily theme of 2026-11-21, day 20778, among three
        # themes is 20778 mod 3 = 0: `d`
        table = [('c', 'c', 'c'), ('a', 'a', 'a'), ('d', 'd', 'd'),
                 ('b', 'd', 'd'),          # named, its set lacks a drawing
                 ('zz', 'd', 'd'),         # a complete set without a name
                 ('alt', 'd', 'd'),        # a set that is not complete
                 ('nowhere', 'd', 'd'),    # no such set: hand-edited, a newer build, a set removed later
                 ('', 'd', 'd'), ('Daily', 'd', 'd'), ('daily', 'daily', 'd')]
        steps = []
        for stored, _theme, _set in table:
            steps += [['stored', stored], ['call', ['read']]]
        results = self.play(steps, scene={'clock': _noon(2026, 11, 21)}, stored='c')
        for (stored, theme, set_name), state in zip(table, results[1::2]):
            with self.subTest(stored=stored):
                self.assertEqual((state['iconTheme'], state['iconSet'], state['probe']['set']),
                                 (theme, set_name, set_name))
                self.assertEqual(_seen(state['probe']['points'], BG), _look('light', set_name))


class TestStoredWord(_Scenes):
    """The current set follows from the setting alone (the fixture: `c` and `d` complete, as the product today)."""
    SETS = TWO
    SCENE = _THEME_SCENE

    def test_the_first_drawing_is_of_the_stored_theme(self):
        # the scene is made with `c` stored: the icon is drawn from `c`, and was never drawn from another set
        for theme in ('light', 'dark'):
            with self.subTest(theme=theme):
                (state,) = self.play([['call', ['read']]], stored='c', theme=theme)
                self.assertEqual((state['iconSet'], state['probe']['set'], state['history']), ('c', 'c', []))
                self.assertEqual(_seen(state['probe']['points'], BG, theme), _look(theme, 'c'))

    def test_a_change_of_the_setting_redraws_the_icon_at_once(self):
        before, _none, after = self.play([['call', ['read']], ['stored', 'c'], ['call', ['read']]], density='3')
        self.assertEqual((before['iconSet'], _seen(before['probe']['points'], BG)), ('d', _look('light', 'd')))
        self.assertEqual((after['iconSet'], after['history'], _seen(after['probe']['points'], BG)),
                         ('c', ['c'], _look('light', 'c')))

    def test_a_one_colour_icon_is_drawn_from_the_current_theme_too(self):
        # an icon its place draws in one colour changes its drawing with the theme, as the two-colour ones do: the
        # left and the right bar of set `d`, then the top and the bottom bar of set `c`, both bars in the one colour
        ink, ground = 'ink', 'ground'
        before, _none, after = self.play([['call', ['read']], ['stored', 'c'], ['call', ['read']]])
        for state, set_name, look in ((before, 'd', (ink, ink, ground, ground, ink, ink)),
                                      (after, 'c', (ground, ground, ink, ink, ink, ink))):
            with self.subTest(theme=set_name):
                icon = state['oneColour']
                self.assertEqual((state['iconSet'], icon['set'], icon['form'], icon['two']),
                                 (set_name, set_name, 'duo', False))
                self.assertEqual(_seen(icon['points'], BG), look)

    def test_a_config_without_the_setting_draws_the_default_set_and_says_nothing(self):
        state, said = self.play([['call', ['read']], ['said', []]], config='bare')
        self.assertEqual((state['iconTheme'], state['iconSet'], state['probe']['set']), ('d', 'd', 'd'))
        # the icon given a set that does not exist, and the one given a set that lacks its name, say nothing either
        self.assertEqual(said, [])

    def test_nothing_can_assign_the_current_set(self):
        answer, state = self.play([['call', ['assignSet', 'c']], ['call', ['read']]])
        self.assertEqual(answer, 'TypeError: Cannot assign to read-only property "iconSet"')
        self.assertEqual((state['iconSet'], state['probe']['set']), ('d', 'd'))

    def test_an_icon_given_a_set_is_drawn_from_it_whatever_the_current_set(self):
        for stored in ('d', 'c'):
            with self.subTest(current=stored):
                (state,) = self.play([['call', ['read']]], stored=stored)
                # a complete set; a set that lacks the name: the default set draws it; a set that does not exist:
                # the default set
                self.assertEqual((state['ownC']['set'], state['ownAlt']['set'], state['ownNowhere']['set']),
                                 ('c', 'd', 'd'))
                self.assertEqual((_seen(state['ownC']['points'], BG), _seen(state['ownAlt']['points'], BG),
                                  _seen(state['ownNowhere']['points'], BG)),
                                 (_look('light', 'c'), _look('light', 'd'), _look('light', 'd')))
                self.assertEqual(state['ownC']['two'], True)


class TestOneThemeOnly(_Scenes):
    SETS = ONE
    SCENE = _THEME_SCENE

    def test_with_one_theme_every_day_is_not_offered_and_reads_as_the_default(self):
        (state,) = self.play([['call', ['read']]], stored='daily')
        self.assertEqual(state['offered'], [['d', 'Amber strand']])
        self.assertEqual((state['dailyOffered'], state['iconTheme'], state['iconSet']), (False, 'd', 'd'))


class TestTheDefaultThemeIsNotTheFirstOffered(_Scenes):
    """The default theme is the default SET of the catalogue, wherever it stands among the themes offered (the
    fixture: `c` is the pipeline's default set; the themes are offered in the order of their names, `d` first)."""
    SETS = TWO
    DEFAULT_SET = 'c'
    SCENE = _THEME_SCENE

    def test_a_word_no_theme_has_reads_as_the_default_theme_not_as_the_first_one_offered(self):
        # (stored word, the setting as read, the set drawn): the brief, acceptance 5: "a value that names no offered
        # theme reads as the default"
        table = [('zebra', 'c', 'c'), ('', 'c', 'c'), ('alt', 'c', 'c'), ('b', 'c', 'c'), ('Daily', 'c', 'c'),
                 ('d', 'd', 'd'), ('c', 'c', 'c')]
        steps = []
        for stored, _theme, _set in table:
            steps += [['stored', stored], ['call', ['read']]]
        results = self.play([['call', ['read']]] + steps, stored='d')
        # the state is produced: two themes are offered, and the first of them is not the default one
        self.assertEqual(results[0]['offered'], [['d', 'Amber strand'], ['c', 'Woven line']])
        for (stored, theme, set_name), state in zip(table, results[2::2]):
            with self.subTest(stored=stored):
                self.assertEqual((state['iconTheme'], state['iconSet'], state['probe']['set']),
                                 (theme, set_name, set_name))
                self.assertEqual(_seen(state['probe']['points'], BG), _look('light', set_name))

    def test_a_config_without_the_setting_draws_the_default_theme(self):
        (state,) = self.play([['call', ['read']]], config='bare')
        self.assertEqual((state['iconTheme'], state['iconSet'], state['probe']['set']), ('c', 'c', 'c'))


def _ms(zone, *moment):
    """the instant of a local date and time in a zone, in ms since the epoch (Python's zone data)"""
    return datetime.datetime(*moment, tzinfo=zoneinfo.ZoneInfo(zone)).timestamp() * 1000


def _noon(year, month, day, zone='UTC'):
    return _ms(zone, year, month, day, 12, 0)


def _day_number(year, month, day):
    """days from 1 January 1970 to a calendar date, by Python's own calendar"""
    return (datetime.date(year, month, day) - datetime.date(1970, 1, 1)).days


class TestEveryDay(_Scenes):
    """"A new theme every day": the theme is a function of the local calendar date over the offered themes (here
    `d` and `c`: an even day number is `d`, an odd one `c`)."""
    SETS = TWO
    SCENE = _THEME_SCENE

    def test_the_worked_example_of_the_report(self):
        # 2026-11-21 is day 20778 (even): `d`; 2026-11-22 is day 20779 (odd): `c`
        self.assertEqual((_day_number(2026, 11, 21), _day_number(2026, 11, 22)), (20778, 20779))
        for date, set_name in (((2026, 11, 21), 'd'), ((2026, 11, 22), 'c')):
            with self.subTest(date=date):
                (state,) = self.play([['call', ['read']]], stored='daily', scene={'clock': _noon(*date)})
                self.assertEqual((state['iconTheme'], state['iconSet'], state['probe']['set'], state['history']),
                                 ('daily', set_name, set_name, []))
                self.assertEqual(_seen(state['probe']['points'], BG), _look('light', set_name))

    def test_the_date_is_the_local_one(self):
        # one instant, three zones: 2026-11-21 23:30 UTC is still 21 November in UTC and in New York, and already
        # 22 November in Berlin and in Tokyo
        instant = _ms('UTC', 2026, 11, 21, 23, 30)
        for zone, set_name in (('UTC', 'd'), ('America/New_York', 'd'), ('Europe/Berlin', 'c'), ('Asia/Tokyo', 'c')):
            with self.subTest(zone=zone):
                (state,) = self.play([['call', ['read']]], tz=zone, stored='daily', scene={'clock': instant})
                self.assertEqual(state['iconSet'], set_name)

    def test_two_days_in_a_row_never_have_the_same_theme(self):
        # across the two daylight-saving changes of 2026 in Berlin and across the new year, each day read early,
        # at noon and late: one theme a day, another one the next day
        days = ([(2026, 3, d) for d in range(27, 32)] + [(2026, 10, d) for d in range(23, 28)]
                + [(2026, 12, 30), (2026, 12, 31), (2027, 1, 1), (2027, 1, 2)])
        steps = []
        for day in days:
            for hour, minute in ((0, 20), (12, 0), (23, 40)):
                steps += [['call', ['setClock', _ms('Europe/Berlin', *day, hour, minute)]], ['states', AWAY_AND_BACK],
                          ['call', ['read']]]
        results = self.play(steps, tz='Europe/Berlin', stored='daily', scene={'clock': _noon(2026, 3, 26)})
        self.assertEqual(results[1::3], [_reached(AWAY_AND_BACK)] * (3 * len(days)))  # (the app left and came back)
        read = [r['iconSet'] for r in results[2::3]]
        by_day = [read[i:i + 3] for i in range(0, len(read), 3)]
        self.assertEqual(by_day, [['dc'[_day_number(*day) % 2]] * 3 for day in days])
        for run in (by_day[0:5], by_day[5:10], by_day[10:14]):  # each run of days in a row alternates
            self.assertEqual([a != b for a, b in zip(run, run[1:])], [True] * (len(run) - 1))

    def test_the_theme_stays_while_the_app_is_on_the_screen_and_turns_when_it_comes_back(self):
        d21, d22, d23 = _noon(2026, 11, 21), _noon(2026, 11, 22), _noon(2026, 11, 23)
        results = self.play([
            ['app_state', None],
            ['call', ['setClock', d22]],          # the day turns before the application has become active
            ['settle', 0.5],                      # (the window is shown: the platform makes the application active)
            ['app_state', None],
            ['call', ['read']],
            ['settle', 1.5],                      # the app stays on the screen
            ['call', ['read']],
            ['states', ['inactive', 'suspended']],  # the user leaves the app
            ['call', ['read']],
            ['states', ['active']],               # and comes back
            ['call', ['read']],
            ['call', ['setClock', d23]],          # the next day comes; a system dialog opens over the app and closes
            ['states', ['inactive', 'active']],
            ['call', ['read']],
        ], settled=False, stored='daily', scene={'clock': d21})
        self.assertEqual((results[0], results[3]), (_STATE['inactive'], _STATE['active']))
        # made on the 21st (`d`). The start is not a return (the app was never left): becoming active for the first
        # time reads no day, and neither does the time on the screen
        self.assertEqual((results[4]['iconSet'], results[4]['history']), ('d', []))
        self.assertEqual((results[6]['iconSet'], results[6]['history'], _seen(results[6]['probe']['points'], BG)),
                         ('d', [], _look('light', 'd')))
        # leaving the app changes nothing by itself
        self.assertEqual(results[7], _reached(['inactive', 'suspended']))
        self.assertEqual((results[8]['iconSet'], results[8]['history']), ('d', []))
        # back after it was left: the theme of the 22nd
        self.assertEqual(results[9], _reached(['active']))
        self.assertEqual((results[10]['iconSet'], results[10]['history'], _seen(results[10]['probe']['points'], BG)),
                         ('c', ['c'], _look('light', 'c')))
        # that return was used up: on the 23rd, active again under a dialog is not another return
        self.assertEqual(results[12], _reached(['inactive', 'active']))
        self.assertEqual((results[13]['iconSet'], results[13]['history']), ('c', ['c']))

    def test_an_app_made_while_it_is_away_reads_the_day_when_it_first_appears(self):
        # the app is started and left before anything is drawn (the scene is made while the application is
        # suspended, on the 21st: `d`); it is first shown on the 22nd: that is a return, the theme of the 22nd, `c`
        # (the icon was made in the theme of the 21st: its one change is to `c`)
        results = self.play([
            ['app_state', None],
            ['call', ['setClock', _noon(2026, 11, 22)]],
            ['settle', 0.5],                      # (the window is shown: the platform makes the application active)
            ['app_state', None],
            ['call', ['read']],
        ], settled=False, states_before=['inactive', 'suspended'], stored='daily',
            scene={'clock': _noon(2026, 11, 21)})
        self.assertEqual((results[0], results[3]), (_STATE['suspended'], _STATE['active']))
        self.assertEqual((results[4]['iconSet'], results[4]['history'], _seen(results[4]['probe']['points'], BG)),
                         ('c', ['c'], _look('light', 'c')))

    def test_a_system_dialog_over_the_app_is_not_a_return_and_a_hidden_app_was_left(self):
        # a permission request or a biometric prompt makes the app inactive and active again while it stays on the
        # screen: the day has turned, the icons do not change under the user's eyes. Then the app is hidden (not
        # suspended) and shown again: that is a return, the theme of the 22nd
        results = self.play([
            ['call', ['read']],
            ['call', ['setClock', _noon(2026, 11, 22)]],
            ['states', ['inactive', 'active']],
            ['call', ['read']],
            ['states', ['inactive', 'active', 'inactive', 'active']],
            ['call', ['read']],
            ['states', ['inactive', 'hidden']],
            ['call', ['read']],
            ['states', ['inactive', 'active']],
            ['call', ['read']],
        ], stored='daily', scene={'clock': _noon(2026, 11, 21)})
        self.assertEqual((results[0]['iconSet'], results[0]['history']), ('d', []))
        self.assertEqual(results[2], _reached(['inactive', 'active']))
        self.assertEqual((results[3]['iconSet'], results[3]['history'], _seen(results[3]['probe']['points'], BG)),
                         ('d', [], _look('light', 'd')))
        self.assertEqual(results[4], _reached(['inactive', 'active', 'inactive', 'active']))
        self.assertEqual((results[5]['iconSet'], results[5]['history']), ('d', []))
        self.assertEqual(results[6], _reached(['inactive', 'hidden']))
        self.assertEqual((results[7]['iconSet'], results[7]['history']), ('d', []))
        self.assertEqual(results[8], _reached(['inactive', 'active']))
        self.assertEqual((results[9]['iconSet'], results[9]['history'], _seen(results[9]['probe']['points'], BG)),
                         ('c', ['c'], _look('light', 'c')))

    def test_a_pick_of_every_day_takes_the_theme_of_the_day_of_the_pick(self):
        # the app was started on the 21st with `d` chosen; on the 22nd, without leaving the app, the user picks
        # "A new theme every day": the theme of the 22nd, `c` (the 21st would give `d`)
        results = self.play([['call', ['read']], ['call', ['setClock', _noon(2026, 11, 22)]], ['stored', 'daily'],
                             ['call', ['read']]], stored='d', scene={'clock': _noon(2026, 11, 21)})
        self.assertEqual((results[0]['iconSet'], results[3]['iconTheme'], results[3]['iconSet']), ('d', 'daily', 'c'))

    def test_a_date_before_1970_still_gives_a_theme(self):
        # 1969-12-31 is day -1: the offered themes are counted round, so it is the last of the two, `c`
        (state,) = self.play([['call', ['read']]], stored='daily', scene={'clock': _noon(1969, 12, 31)})
        self.assertEqual((_day_number(1969, 12, 31), state['iconSet']), (-1, 'c'))


class TestEveryDayOnTheProductClock(_Scenes):
    """The theme of today by the clock the PRODUCT reads (no seam): `daily` is stored, and the date expected is
    today's local date by Python's clock and zone data, in two zones that are a whole day apart."""
    SETS = TWO
    SCENE = _PRODUCT_CLOCK_SCENE
    # UTC+14 and UTC-10, neither with daylight saving: at any instant the local date of the first is the day after
    # the local date of the second, and both pass midnight at the same instant
    ZONES = ('Pacific/Kiritimati', 'Pacific/Honolulu')

    def _today(self):
        return [datetime.datetime.now(zoneinfo.ZoneInfo(zone)).date() for zone in self.ZONES]

    def test_the_theme_is_the_one_of_the_local_date_of_today(self):
        for _attempt in range(2):  # (a run that midnight of the two zones falls into is made once more)
            dates = self._today()
            states = [self.play([['call', ['read']]], tz=zone, stored='daily')[0] for zone in self.ZONES]
            if self._today() == dates:
                break
        self.assertEqual(self._today(), dates)  # (the dates did not move while the scenes ran)
        self.assertEqual((dates[0] - dates[1]).days, 1)
        expected = ['dc'[(date - datetime.date(1970, 1, 1)).days % 2] for date in dates]
        self.assertEqual(sorted(expected), ['c', 'd'])  # (one day apart: the two themes, one each)
        self.assertEqual([(s['iconTheme'], s['iconSet'], s['probe']['set'], s['history']) for s in states],
                         [('daily', set_name, set_name, []) for set_name in expected])
        self.assertEqual([_seen(s['probe']['points'], BG) for s in states],
                         [_look('light', set_name) for set_name in expected])


class TestEveryDayOfThree(_Scenes):
    SETS = THREE
    SCENE = _THEME_SCENE

    def test_three_themes_take_turns(self):
        # days 20778 .. 20781 modulo 3 are 0, 1, 2, 0: the themes in the order they are offered, and round again
        steps = []
        for day in (21, 22, 23, 24):
            steps += [['call', ['setClock', _noon(2026, 11, day)]], ['states', AWAY_AND_BACK], ['call', ['read']]]
        results = self.play(steps, stored='daily', scene={'clock': _noon(2026, 11, 20)})
        self.assertEqual(results[1::3], [_reached(AWAY_AND_BACK)] * 4)  # (the app left and came back)
        self.assertEqual([r['iconSet'] for r in results[2::3]], ['d', 'c', 'a', 'd'])


# ---------------------------------------------------------------------------------------------------- the dialog
# what a scene can tell of the dialog on top: its rows with their texts, icons and indicator, in window coordinates
_DIALOG_HELPERS = r"""
    TestCase { id: tc; when: false; name: 'gestures' }
    function _box(item) {
        var p = item.mapToItem(null, 0, 0)
        return [p.x, p.y, item.width, item.height]
    }
    function _texts(item, acc) {
        if (!item || !item.visible)
            return acc
        if (item.lineCount !== undefined && item.truncated !== undefined) {
            if (item.text !== '')
                acc.push({ text: item.text, box: _box(item), truncated: item.truncated, lines: item.lineCount,
                           contentWidth: item.contentWidth, contentHeight: item.contentHeight,
                           size: item.font.pixelSize })
            return acc
        }
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            _texts(kids[i], acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            _texts(item.contentItem, acc)
        return acc
    }
    function _icons(item, acc) {
        if (!item || !item.visible)
            return acc
        if (item.twoColour !== undefined && item.drawnSet !== undefined) {
            var p = item.mapToItem(null, 0, 0)
            acc.push({ name: item.iconName, set: item.drawnSet, two: item.twoColour, form: item.form,
                       size: item.size, at: [p.x, p.y, item.size] })
            return acc
        }
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            _icons(kids[i], acc)
        return acc
    }
    function _rowItems(dialog) {
        var rows = []
        var content = dialog.contentItem.contentItem.children
        for (var c = 0; c < content.length; c++) {
            var column = content[c]
            for (var i = 0; i < column.children.length; i++)
                if (column.children[i].modelData !== undefined && column.children[i].checked !== undefined)
                    rows.push(column.children[i])
        }
        return rows
    }
    function _dialogState(dialog) {
        if (!dialog)
            return null
        var list = dialog.contentItem
        var out = { title: dialog.title, opened: dialog.opened, box: _box(dialog.background),
                    window: [app.contentItem.width, app.contentItem.height],
                    headline: _texts(dialog.header, []), buttons: _texts(dialog.footer, []),
                    list: { box: _box(list), contentHeight: list.contentHeight, contentY: list.contentY,
                            interactive: list.interactive },
                    rows: [] }
        var rows = _rowItems(dialog)
        for (var i = 0; i < rows.length; i++) {
            var row = rows[i]
            out.rows.push({ value: row.modelData.value, checked: row.checked, box: _box(row),
                            texts: _texts(row.contentItem, []), icons: _icons(row.contentItem, []),
                            indicator: _box(row.indicator) })
        }
        return out
    }
    // a press at a place of a row, 20 moves, a release: a tap when dx and dy are 0
    function _drag(kind, x0, y0, dx, dy) {
        var steps = 20
        var target = app.contentItem
        if (kind === 'touch') {
            var s = tc.touchEvent(target)
            s.press(0, target, x0, y0); s.commit()
            for (var i = 1; i <= steps; i++) {
                tc.wait(8)
                s = tc.touchEvent(target); s.move(0, target, x0 + dx * i / steps, y0 + dy * i / steps); s.commit()
            }
            s = tc.touchEvent(target); s.release(0, target, x0 + dx, y0 + dy); s.commit()
        } else if (dx === 0 && dy === 0) {
            tc.mouseClick(target, x0, y0)
        } else {
            tc.mousePress(target, x0, y0)
            for (var j = 1; j <= steps; j++) {
                tc.wait(8)
                tc.mouseMove(target, x0 + dx * j / steps, y0 + dy * j / steps)
            }
            tc.mouseRelease(target, x0 + dx, y0 + dy)
        }
        tc.wait(400)
    }
    function _rowOf(dialog, value) {
        var rows = _rowItems(dialog)
        for (var i = 0; i < rows.length; i++)
            if (rows[i].modelData.value === value)
                return rows[i]
        return null
    }
    // the middle of what a row shows of itself in the list, on its text (`part` 'text') or on its circle
    function _placeOn(dialog, value, part) {
        var row = _rowOf(dialog, value)
        var list = dialog.contentItem
        var top = Math.max(row.mapToItem(null, 0, 0).y, list.mapToItem(null, 0, 0).y)
        var bottom = Math.min(row.mapToItem(null, 0, row.height).y, list.mapToItem(null, 0, list.height).y)
        var x = part === 'circle' ? row.indicator.mapToItem(null, row.indicator.width / 2, 0).x
                                  : row.mapToItem(null, 60, 0).x
        return { x: x, y: (top + bottom) / 2, shown: bottom - top }
    }
"""

_DIALOG_SCENE = r"""
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
    property int statusBarHeight: 24
    property int navigationBarHeight: 48
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.foreground: m3.surfaceOn

    property var picked: []
    property int closed: 0
    M3IconThemeDialog {
        id: dialog
        onSelected: (value) => { app.picked.push(value) }
        onClosed: app.closed++
    }
""" + _DIALOG_HELPERS + r"""
    // the dialog as the Settings row opens it: a title, the choices, the current one
    function openWith(json) {
        var given = JSON.parse(json)
        if (dialog.opened) {
            dialog.close()
            tc.wait(400)
        }
        picked = []
        dialog.title = given.title
        dialog.model = given.model
        dialog.currentValue = given.current
        dialog.open()
        tc.wait(500)
        return read()
    }
    function read() {
        var out = _dialogState(dialog)
        out.picked = picked.slice()
        out.surface = '' + m3.surfaceContainerHigh
        out.iconSet = m3.iconSet
        return JSON.stringify(out)
    }
    function scrollToEnd() {
        var list = dialog.contentItem
        list.contentY = Math.max(0, list.contentHeight - list.height)
        tc.wait(100)
        return read()
    }
    function gesture(json) {
        var g = JSON.parse(json)
        var list = dialog.contentItem
        var at = _placeOn(dialog, g.value, g.part)
        var before = { contentY: list.contentY, picked: picked.slice(), opened: dialog.opened }
        _drag(g.kind, at.x, at.y, g.dx, g.dy)
        return JSON.stringify({ before: before, shown: at.shown, contentY: list.contentY, picked: picked.slice(),
                                opened: dialog.opened, drag: Qt.styleHints.startDragDistance,
                                checked: _rowItems(dialog).filter(function(r) { return r.checked })
                                                          .map(function(r) { return r.modelData.value }) })
    }
    function tapCancel() {
        var button = _texts(dialog.footer, [])[0].box
        _drag('touch', button[0] + button[2] / 2, button[1] + button[3] / 2, 0, 0)
        return read()
    }
}
"""


def _model(names, daily, supporting):
    """the choices as the Settings row gives them to the dialog: themes with their set, then the daily choice"""
    return ([{'value': value, 'text': text, 'iconSet': value} for value, text in names]
            + [{'value': 'daily', 'text': daily, 'supporting': supporting}])


ENGLISH = {'title': 'Icon theme', 'model': _model(NAMES[:2], DAILY, DAILY_SUPPORTING)}
# the Russian of the brief (acceptance 9) and of the catalogue (the linter
# TestShippedThemes.test_the_russian_of_the_layout_cells_is_the_one_of_the_catalogue holds them together)
RUSSIAN = {'title': 'Тема значков',
           'model': _model([['d', 'Янтарная прядь'], ['c', 'Плетёная линия']], 'Каждый день новая',
                           'Каждый день значки рисуются в другой из этих тем.')}
# texts no language has: a name of many words, a word longer than a row, four themes
LONG = {'title': 'Die Darstellung der Symbole der Anwendung',
        'model': _model([['d', 'A theme whose name goes on over more lines than one would think a name needs'],
                         ['c', 'Donaudampfschifffahrtsgesellschaftskapitaensmuetzenabzeichen'],
                         ['a', 'Ribbon'], ['zz', 'Solid silhouette']],
                        'A new theme on each day of the week and of the year',
                        'A supporting line that is long too: each day the icons are drawn in another theme.')}
SCALES = {'x1': {'setting': 100, 'phone': 1.0}, 'x3': {'setting': 150, 'phone': 2.0}}  # the brief: 150 % x 2.0


def _inside(inner, outer, slack=0.5):
    return (inner[0] >= outer[0] - slack and inner[1] >= outer[1] - slack
            and inner[0] + inner[2] <= outer[0] + outer[2] + slack
            and inner[1] + inner[3] <= outer[1] + outer[3] + slack)


class TestTheDialog(_Scenes):
    """The real M3IconThemeDialog at 360 dp, opened as the Settings row opens it."""
    SETS = THREE
    SCENE = _DIALOG_SCENE
    RUNS = [(density, theme, scale) for density, theme in (('1', 'light'), ('1', 'dark'), ('3', 'dark'))
            for scale in ('x1', 'x3')]
    TEXTS = {'english': ENGLISH, 'russian': RUSSIAN, 'long': LONG}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.opened = {}
        for density, theme, scale in cls.RUNS:
            steps = []
            for texts in cls.TEXTS.values():
                for current in ('d', 'daily'):
                    steps += [['call', ['openWith', json.dumps(dict(texts, current=current))]],
                              ['call', ['scrollToEnd']]]
            steps.append(['said', []])
            results = cls.play(steps, density=density, theme=theme, stored='c', **SCALES[scale])
            keys = [(name, current) for name in cls.TEXTS for current in ('d', 'daily')]
            cls.opened[(density, theme, scale)] = dict(
                {key: {'open': results[2 * i], 'end': results[2 * i + 1]} for i, key in enumerate(keys)},
                said=results[-1])

    def each(self):
        for run in self.RUNS:
            for name in self.TEXTS:
                for current in ('d', 'daily'):
                    yield run, name, current, self.opened[run][(name, current)]

    def test_every_theme_shows_its_name_and_seven_icons_in_its_own_drawings(self):
        for run, name, current, states in self.each():
            if name == 'long':
                continue
            texts = self.TEXTS[name]
            state = states['open'] if run[2] == 'x1' else states['end']
            with self.subTest(run=run, texts=name, current=current):
                self.assertEqual(state['headline'][0]['text'], texts['title'])
                self.assertEqual([[r['value']] + [t['text'] for t in r['texts']] for r in state['rows']],
                                 [[m['value'], m['text']] + ([m['supporting']] if 'supporting' in m else [])
                                  for m in texts['model']])
                # the current theme of the scene is `c`: each row is drawn from its own set all the same
                self.assertEqual(state['iconSet'], 'c')
                self.assertEqual([[(i['name'], i['set'], i['two'], i['form'], i['size']) for i in r['icons']]
                                  for r in state['rows']],
                                 [[(n, 'd', True, 'duo', 24) for n in SEVEN], [(n, 'c', True, 'duo', 24) for n in SEVEN],
                                  []])

    def test_the_icons_of_a_row_show_the_two_colours_of_its_theme(self):
        for run, name, current, states in self.each():
            if name != 'english' or run[2] != 'x1':
                continue
            state = states['open']
            with self.subTest(run=run, current=current):
                self.assertEqual(state['list']['contentY'], 0)  # (every row is in view: the pixels are the rows')
                for row in state['rows'][:2]:
                    self.assertEqual([_seen(i['points'], state['surface'], run[1]) for i in row['icons']],
                                     [_look(run[1], row['value'])] * 7)

    def test_nothing_is_cut(self):
        for run, name, current, states in self.each():
            state = states['open']
            with self.subTest(run=run, texts=name, current=current):
                self.assertEqual(self.opened[run]['said'], [])
                dialog, window = state['box'], [0, 0] + state['window']
                self.assertEqual(state['window'], [360, 800])
                self.assertEqual((round(dialog[0], 3), round(dialog[2], 3)), (24, 312))
                self.assertEqual(_inside(dialog, window), True, dialog)
                texts = state['headline'] + state['buttons'] + [t for r in state['rows'] for t in r['texts']]
                # every text is whole: not elided, not wider than its box, all its lines inside its box
                self.assertEqual([t['text'] for t in texts if t['truncated']], [])
                self.assertEqual([t['text'] for t in texts if t['contentWidth'] > t['box'][2] + 0.5], [])
                self.assertEqual([t['text'] for t in texts if t['contentHeight'] > t['box'][3] + 0.5], [])
                self.assertEqual([t['text'] for t in state['headline'] + state['buttons']
                                  if not _inside(t['box'], dialog)], [])
                # a row holds its texts and its icons, beside its circle; the rows follow each other
                for row in state['rows']:
                    box, circle = row['box'], row['indicator']
                    parts = [t['box'] for t in row['texts']] + [i['at'][:2] + [i['size']] * 2 for i in row['icons']]
                    self.assertEqual([p for p in parts if not _inside(p, box)], [], row['value'])
                    self.assertEqual([p for p in parts if p[0] + p[2] > circle[0] + 0.5], [], row['value'])
                    self.assertEqual(_inside(circle, box), True, row['value'])
                    for a in parts:
                        for b in parts:
                            if a is not b:
                                self.assertEqual(a[1] + a[3] <= b[1] + 0.5 or b[1] + b[3] <= a[1] + 0.5
                                                 or a[0] + a[2] <= b[0] + 0.5 or b[0] + b[2] <= a[0] + 0.5, True,
                                                 (row['value'], a, b))
                tops = [r['box'][1] for r in state['rows']]
                self.assertEqual([round(r['box'][1] + r['box'][3], 3) for r in state['rows']][:-1],
                                 [round(t, 3) for t in tops[1:]])
                self.assertEqual({(round(r['box'][0], 3), round(r['box'][2], 3)) for r in state['rows']}, {(24, 312)})

    def test_at_360_dp_the_seven_icons_stand_in_one_line(self):
        for run, name, current, states in self.each():
            if name == 'long':
                continue
            state = states['open'] if run[2] == 'x1' else states['end']
            with self.subTest(run=run, texts=name, current=current):
                for row in state['rows'][:2]:
                    xs = [round(i['at'][0] - row['box'][0], 3) for i in row['icons']]
                    self.assertEqual(len({round(i['at'][1], 3) for i in row['icons']}), 1)
                    # 24 from the edge of the dialog, 24 wide, 8 apart
                    self.assertEqual(xs, [24 + 32 * k for k in range(7)])

    def test_the_list_scrolls_when_the_rows_are_higher_than_the_room(self):
        for run, name, current, states in self.each():
            state, end = states['open'], states['end']
            with self.subTest(run=run, texts=name, current=current):
                viewport = state['list']['box']
                rows_height = sum(r['box'][3] for r in state['rows'])
                self.assertEqual(round(state['list']['contentHeight'], 3), round(rows_height, 3))
                fits = rows_height <= viewport[3] + 0.5
                # at 100 % the rows fit, at x3 they do not (the state is produced, not assumed)
                self.assertEqual(fits, run[2] == 'x1', rows_height)
                self.assertEqual(state['list']['interactive'], not fits)
                # at the end of the list the last row ends where the list ends: every row can be reached
                last, list_end = end['rows'][-1]['box'], end['list']['box']
                self.assertEqual(round(last[1] + last[3], 2), round(list_end[1] + list_end[3], 2))
                self.assertEqual(round(end['list']['contentY'], 2), round(max(0, rows_height - viewport[3]), 2))

    def test_the_dialog_opens_with_its_current_choice_checked_and_in_view(self):
        for run, name, current, states in self.each():
            state = states['open']
            with self.subTest(run=run, texts=name, current=current):
                self.assertEqual([r['value'] for r in state['rows'] if r['checked']], [current])
                viewport = state['list']['box']
                row = next(r for r in state['rows'] if r['checked'])['box']
                shown = min(row[1] + row[3], viewport[1] + viewport[3]) - max(row[1], viewport[1])
                # the whole row, or as much of it as the list is high
                self.assertEqual(round(shown, 2), round(min(row[3], viewport[3]), 2))


class TestTheDialogIsUsed(_Scenes):
    """Gestures on the real dialog: a tap picks and closes, Cancel closes without a pick, a swipe up or down that
    starts on a row never picks (BR-72), where the list scrolls and where it fits."""
    SETS = TWO
    SCENE = _DIALOG_SCENE
    LONG_SWIPE = 150
    SHORT_SWIPE = 24

    def _play(self, scale, gestures, current='d'):
        steps = []
        for g in gestures:
            steps += [['call', ['openWith', json.dumps(dict(ENGLISH, current=current))]],
                      ['call', ['gesture', json.dumps(g)]]]
        results = self.play(steps, stored='d', **SCALES[scale])
        return list(zip(results[0::2], results[1::2]))

    def test_a_tap_picks_the_row_and_closes_the_dialog(self):
        for scale in SCALES:
            gestures = [{'value': value, 'part': part, 'kind': kind, 'dx': dx, 'dy': dy}
                        for value in ('c', 'daily', 'd') for part in ('text', 'circle')
                        for kind, dx, dy in (('touch', 0, 0), ('mouse', 0, 0), ('touch', 1, 3))]
            for g, (opened, r) in zip(gestures, self._play(scale, gestures)):
                with self.subTest(scale=scale, **g):
                    self.assertGreater(r['shown'], 0)  # (a part of the row is in view: there is a place to tap)
                    self.assertLess(abs(g['dy']), r['drag'])
                    self.assertEqual(r['before'], {'contentY': 0, 'picked': [], 'opened': True})
                    self.assertEqual((r['picked'], r['opened']), ([g['value']], False))

    def test_a_swipe_on_a_row_picks_nothing(self):
        for scale in SCALES:
            # a long swipe leaves the row; a short one ends inside it, where Qt by itself would click the row
            gestures = [{'value': 'c', 'part': part, 'kind': kind, 'dx': 0, 'dy': sign * length}
                        for part in ('text', 'circle') for kind in ('touch', 'mouse') for sign in (1, -1)
                        for length in (self.LONG_SWIPE, self.SHORT_SWIPE)]
            for g, (opened, r) in zip(gestures, self._play(scale, gestures)):
                with self.subTest(scale=scale, **g):
                    self.assertGreater(r['shown'], 0)
                    self.assertGreater(abs(g['dy']), r['drag'])
                    if abs(g['dy']) == self.SHORT_SWIPE:  # (it starts in the middle of what the row shows)
                        self.assertGreater(r['shown'], 2 * self.SHORT_SWIPE)
                    self.assertEqual(r['before'], {'contentY': 0, 'picked': [], 'opened': True})
                    self.assertEqual((r['picked'], r['opened'], r['checked']), ([], True, ['d']))
                    scrolls = opened['list']['interactive']
                    self.assertEqual(scrolls, scale == 'x3')
                    # a finger moving up moves the list where it can move; down from its top it cannot
                    self.assertEqual(r['contentY'] > 0, scrolls and g['dy'] < 0, r['contentY'])

    def test_cancel_closes_without_a_pick(self):
        for scale in SCALES:
            with self.subTest(scale=scale):
                opened, after = self.play([['call', ['openWith', json.dumps(dict(ENGLISH, current='c'))]],
                                           ['call', ['tapCancel']]], stored='c', **SCALES[scale])
                self.assertEqual(([t['text'] for t in opened['buttons']], opened['opened']), (['Cancel'], True))
                self.assertEqual((after['picked'], after['opened']), ([], False))


# ------------------------------------------------------------------------------------------ the row of Settings
# The real SettingsTab over the real QEConfig. Of what the tab reads besides (Daemon, Network, Biometrics, the
# plugins) the scene has nothing: those rows of the tab say so and stay as they are made; the cells read the
# Appearance group only.
_SETTINGS_SCENE = r"""
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
    property int statusBarHeight: 24
    property int navigationBarHeight: 48
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.foreground: m3.surfaceOn

    SettingsTab { id: tab; anchors.fill: parent; anchors.bottomMargin: 80 }
    // a screen under the dialog: the navigation bar of the main view, with the four tabs
    M3NavigationBar {
        id: bar
        anchors.bottom: parent.bottom
        width: parent.width
        currentIndex: 3
        model: [{ iconName: 'account_balance_wallet', text: 'Home' }, { iconName: 'hub', text: 'Channels' },
                { iconName: 'history', text: 'History' }, { iconName: 'settings', text: 'Settings' }]
    }
""" + _DIALOG_HELPERS + r"""
    function _find(item, headline) {
        if (item.headline !== undefined && item.headline === headline)
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var found = _find(kids[i], headline)
            if (found)
                return found
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return _find(item.contentItem, headline)
        return null
    }
    function _top() { return activeDialogs.length > 0 ? activeDialogs[activeDialogs.length - 1] : null }
    function read() {
        var row = _find(tab, 'Icon theme')
        var group = []
        for (var i = 0; i < row.parent.children.length; i++)
            if (row.parent.children[i].headline !== undefined)
                group.push(row.parent.children[i].headline)
        return JSON.stringify({ group: group, supporting: row.supporting, iconTheme: m3.iconTheme, iconSet: m3.iconSet,
                                dialogs: activeDialogs.length, dialog: _dialogState(_top()),
                                bar: _icons(bar, []), ground: '' + m3.surfaceContainer })
    }
    function tapRow() {
        var row = _find(tab, 'Icon theme')
        var p = row.mapToItem(null, row.width / 2, row.height / 2)
        _drag('touch', p.x, p.y, 0, 0)
        return read()
    }
    function tapChoice(value) {
        var at = _placeOn(_top(), value, 'text')
        _drag('touch', at.x, at.y, 0, 0)
        tc.wait(300)
        return read()
    }
    function tapCancel() {
        var button = _texts(_top().footer, [])[0].box
        _drag('touch', button[0] + button[2] / 2, button[1] + button[3] / 2, 0, 0)
        tc.wait(300)
        return read()
    }
    // the two other ways out of a dialog: a tap beside it (the answer has the place of the tap), the Escape key
    function tapOutside() {
        var box = _box(_top().background)
        var at = [box[0] / 2, box[1] / 2]
        _drag('touch', at[0], at[1], 0, 0)
        tc.wait(300)
        var out = JSON.parse(read())
        out.tapped = at
        return JSON.stringify(out)
    }
    function pressEscape() {
        tc.keyClick(Qt.Key_Escape)
        tc.wait(300)
        return read()
    }
}
"""


class _RealSettings(_Scenes):
    """The real Settings tab over the real QEConfig and a real config file."""
    SCENE = _SETTINGS_SCENE

    def _settings(self, steps, **args):
        base = tempfile.mkdtemp(prefix='electrum-unittest-base-')
        self.addCleanup(shutil.rmtree, base)
        return self.play(steps, config='real', path=os.path.join(base, 'electrum'), **args)


class TestTheRowOfSettingsWithOneTheme(_RealSettings):
    """The row where one theme alone is complete: there is nothing to take turns with, so "A new theme every day" is
    not among the choices (the brief, acceptance 4 and 6: only what can be drawn is offered)."""
    SETS = ONE

    def test_the_choice_has_the_one_theme_and_no_theme_every_day(self):
        # a new config, and a config where the daily word is stored (left by a build that had two themes)
        for stored in (None, 'daily'):
            with self.subTest(stored=stored):
                args = {} if stored is None else {'stored': stored}
                row, opened, closed, disk = self._settings(
                    [['call', ['read']], ['call', ['tapRow']], ['call', ['tapCancel']], ['on_disk', None]], **args)
                self.assertEqual((row['supporting'], row['iconTheme'], row['iconSet']), ('Amber strand', 'd', 'd'))
                self.assertEqual((opened['dialogs'], opened['dialog']['opened']), (1, True))
                self.assertEqual([[r['value'], r['checked']] + [t['text'] for t in r['texts']]
                                  for r in opened['dialog']['rows']], [['d', True, 'Amber strand']])
                self.assertEqual([[(i['name'], i['set']) for i in r['icons']] for r in opened['dialog']['rows']],
                                 [[(n, 'd') for n in SEVEN]])
                # looking wrote nothing: the word stays as it was stored
                self.assertEqual((closed['dialogs'], disk['has_key'], disk['value']), (0, stored is not None, stored))


class TestTheRowOfSettings(_RealSettings):
    """The real Settings tab over the real QEConfig and a real config file: the row, its choice, the one write."""
    SETS = TWO

    def _bar(self, state, theme, set_name):
        """the four tabs of the navigation bar under the dialog: drawn from the set, in its two colours (the tab
        that is selected stands on the pill of the bar, the others on the bar)"""
        self.assertEqual([(i['name'], i['set'], i['two']) for i in state['bar']],
                         [(name, set_name, True) for name in SEVEN[:4]])
        for icon in state['bar'][:3]:
            self.assertEqual(_seen(icon['points'], state['ground'], theme), _look(theme, set_name), icon['name'])

    def test_the_row_stands_right_after_theme_and_names_the_current_choice(self):
        (state,) = self._settings([['call', ['read']]])
        self.assertEqual(state['group'][:3], ['Theme', 'Icon theme', 'Text size'])
        self.assertEqual((state['supporting'], state['iconTheme'], state['dialogs']), ('Amber strand', 'd', 0))
        for stored, supporting in (('c', 'Woven line'), ('daily', DAILY), ('zebra', 'Amber strand'),
                                   (['c'], 'Amber strand')):
            with self.subTest(stored=stored):
                (state,) = self._settings([['call', ['read']]], stored=stored)
                self.assertEqual(state['supporting'], supporting)

    def test_a_tap_opens_the_choice_of_the_themes_offered(self):
        for theme in ('light', 'dark'):
            with self.subTest(theme=theme):
                before, opened, disk = self._settings([['call', ['read']], ['call', ['tapRow']], ['on_disk', None]],
                                                      theme=theme, stored='c')
                dialog = opened['dialog']
                self.assertEqual((before['dialogs'], opened['dialogs'], dialog['title'], dialog['opened']),
                                 (0, 1, 'Icon theme', True))
                self.assertEqual([[r['value'], r['checked']] + [t['text'] for t in r['texts']] for r in dialog['rows']],
                                 [['d', False, 'Amber strand'], ['c', True, 'Woven line'],
                                  ['daily', False, DAILY, DAILY_SUPPORTING]])
                self.assertEqual([[(i['name'], i['set']) for i in r['icons']] for r in dialog['rows']],
                                 [[(n, 'd') for n in SEVEN], [(n, 'c') for n in SEVEN], []])
                self.assertEqual(disk['value'], 'c')

    def test_a_pick_is_stored_and_redraws_the_screen_at_once(self):
        for theme in ('light', 'dark'):
            with self.subTest(theme=theme):
                results = self._settings([
                    ['call', ['read']], ['on_disk', None],
                    ['call', ['tapRow']], ['call', ['tapChoice', 'c']], ['on_disk', None],
                    ['call', ['tapRow']], ['call', ['tapChoice', 'daily']], ['on_disk', None],
                    ['call', ['tapRow']], ['call', ['tapChoice', 'd']], ['on_disk', None],
                ], theme=theme, density='3')
                start, picked_c, picked_daily, picked_d = results[0], results[3], results[6], results[9]
                # a new config (the cell stored only the colour theme in it): no icon theme stored, the default
                # theme on the screen
                self.assertEqual((results[1]['has_key'], results[1]['value']), (False, None))
                self.assertEqual((start['iconSet'], start['supporting']), ('d', 'Amber strand'))
                self._bar(start, theme, 'd')
                # the pick: stored, the dialog gone, the row names it, the screen under the dialog re-drawn
                self.assertEqual(results[4]['value'], 'c')
                self.assertEqual((picked_c['dialogs'], picked_c['iconTheme'], picked_c['iconSet'],
                                  picked_c['supporting']), (0, 'c', 'c', 'Woven line'))
                self._bar(picked_c, theme, 'c')
                self.assertEqual(results[7]['value'], 'daily')
                self.assertEqual((picked_daily['dialogs'], picked_daily['iconTheme'], picked_daily['supporting']),
                                 (0, 'daily', DAILY))
                self.assertEqual(results[10]['value'], 'd')
                self.assertEqual((picked_d['iconSet'], picked_d['supporting']), ('d', 'Amber strand'))
                self._bar(picked_d, theme, 'd')

    def test_looking_writes_nothing_and_a_word_no_theme_has_stays_until_a_pick(self):
        # a new config: the tab is shown, the choice opened and cancelled: nothing is stored
        results = self._settings([['call', ['read']], ['call', ['tapRow']], ['call', ['tapCancel']], ['on_disk', None]])
        self.assertEqual((results[1]['dialogs'], results[2]['dialogs']), (1, 0))
        self.assertEqual(results[3]['has_key'], False)
        # a stored word no theme has: read as the default (the row, the choice, the drawings), still stored after
        # the choice was opened and cancelled, replaced by the pick
        results = self._settings([['call', ['read']], ['call', ['tapRow']], ['call', ['tapCancel']], ['on_disk', None],
                                  ['call', ['tapRow']], ['call', ['tapChoice', 'd']], ['on_disk', None]],
                                 stored='zebra')
        self.assertEqual((results[0]['iconTheme'], results[0]['iconSet'], results[0]['supporting']),
                         ('d', 'd', 'Amber strand'))
        self.assertEqual([r['value'] for r in results[1]['dialog']['rows'] if r['checked']], ['d'])
        self.assertEqual(results[3]['value'], 'zebra')
        self.assertEqual((results[6]['value'], results[5]['iconSet']), ('d', 'd'))

    def test_a_tap_beside_the_choice_and_escape_close_it_without_a_pick(self):
        # the two ways out of the choice besides Cancel, with a word no theme has stored: the choice is gone, nothing
        # is picked, the word is still stored
        results = self._settings([['call', ['tapRow']], ['call', ['tapOutside']], ['on_disk', None],
                                  ['call', ['tapRow']], ['call', ['pressEscape']], ['on_disk', None]], stored='zebra')
        for way, (opened, closed, disk) in (('a tap beside it', results[0:3]), ('Escape', results[3:6])):
            with self.subTest(way=way):
                self.assertEqual((opened['dialogs'], opened['dialog']['opened']), (1, True))
                self.assertEqual((closed['dialogs'], closed['iconTheme'], closed['iconSet'], closed['supporting']),
                                 (0, 'd', 'd', 'Amber strand'))
                self.assertEqual((disk['has_key'], disk['value']), (True, 'zebra'))
        # the tap was beside the dialog, in the window: left of it and above it
        box, at = results[0]['dialog']['box'], results[1]['tapped']
        self.assertEqual((round(box[0], 3), round(at[0], 3), 0 < at[1] < box[1]), (24, 12, True))


if __name__ == '__main__':
    unittest.main()
