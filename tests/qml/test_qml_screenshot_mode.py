"""The hidden screenshot mode of a TEST build (BR-212, track play-listing, plan v2): the stand of the store screenshots
writes the raw config key `platurum_screenshot_mode` (JSON true) before the app starts, and only a test build hides the
network chip of Home; a release build (package app.platurum.wallet) never does, whatever its config holds.

- TestScreenshotModeDecision (U1-U8, U2b): QEConfig.screenshotMode over a real SimpleConfig whose file is written as the
  stand writes it. Only the inputs are patched — Android, the package of the running app, the debuggable flag — never
  the decision. The order is the plan's: the stored key first (nothing else asked when it is not exactly true), then
  Android, the package (equality with the test package), the debuggable build. U2b: the release build as it is built
  (the release package AND not debuggable).
- TestScreenshotModeWriters (P-1, P-2): who may turn the mode on, by behaviour (no source read): a release build as it
  is built, over a config whose every raw key (one that is not a ConfigVar) reads true, keeps the mode off; the Qt
  property is constant, not writable, without a notify signal, and no method of QEConfig carries the mode's name.
- TestScreenshotModeOnHome (B1-B6): the real HomeTab and the real QEConfig in a subprocess (offscreen, Material,
  Roboto; the fixture and the driver of test_qml_icon_themes.py, the driver COPIED here with the three inputs patched
  around the one construction of QEConfig), the network stubbed: connected, a test network named regtest, the map's
  progress without a number. Which chips Home shows, and that nothing else of Home moves.
- TestScreenshotModeReaders (L1, L3): linters — they read product files as text.

The expected values are literals written by hand from the plan (the chips' texts and tones, the packages); the release
package and the test package are also read from the build scripts that set them (L3).
"""
import contextlib
import json
import os
import re
import shutil
import tempfile
import unittest
from unittest import mock

from electrum import SimpleConfig
from electrum.gui.qml.qeconfig import QEConfig

from . import test_qml_icon_themes as theme_cells
from . import test_qml_icons as icon_cells
from .qt_util import QETestCase, qt_test

KEY = 'platurum_screenshot_mode'
TEST_ID = 'app.platurum.test.electrum'
RELEASE_ID = 'app.platurum.wallet'
ABSENT = object()


@contextlib.contextmanager
def _inputs(android, package=TEST_ID, debuggable=True):
    """the three inputs of the decision, as a device would give them; yields the mocks of the package and the
    debuggable lookups (to count the calls)"""
    with mock.patch('electrum.platform.is_android', return_value=android), \
            mock.patch('electrum.util.get_android_package_name', return_value=package) as pkg, \
            mock.patch('electrum.util.is_android_debug_apk', return_value=debuggable) as dbg:
        yield pkg, dbg


class _MadeOverAConfig:
    """the helpers of the cells that make a QEConfig (U, P): a SimpleConfig over a fresh directory whose config file is
    written as the stand writes it, and the one QEConfig made over it (QEConfig.instance restored after the cell). The
    cells run in the Qt thread of QETestCase (@qt_test): it waits for the app of the harness before the cell, so that
    tearDown never meets an app not yet made"""

    def setUp(self):
        super().setUp()
        self.base = tempfile.mkdtemp(prefix='electrum-unittest-screenshot-mode-')
        self.addCleanup(shutil.rmtree, self.base)
        saved = QEConfig.instance
        self.addCleanup(setattr, QEConfig, 'instance', saved)
        self.n = 0

    def _config(self, stored):
        """a SimpleConfig over a fresh directory whose config file holds the key as `stored` (or not at all)"""
        self.n += 1
        path = os.path.join(self.base, str(self.n))
        os.makedirs(path)
        data = {'config_version': 3}
        if stored is not ABSENT:
            data[KEY] = stored
        with open(os.path.join(path, 'config'), 'w', encoding='utf-8') as f:
            json.dump(data, f)
        return SimpleConfig({'electrum_path': path})

    def _make(self, config):
        QEConfig.instance = None
        q = QEConfig(config)
        self.addCleanup(setattr, QEConfig, 'instance', None)
        return q


class TestScreenshotModeDecision(_MadeOverAConfig, QETestCase):
    """U1-U8, U2b: QEConfig.screenshotMode, decided once when QEConfig is made, over a config file written as the stand
    writes it"""

    @qt_test
    def test_u1_a_test_build_with_the_key_hides_the_chip(self):
        config = self._config(True)
        with _inputs(True, TEST_ID, True):
            with self.assertLogs('electrum.gui.qml.qeconfig', level='INFO') as logs:
                q = self._make(config)
        self.assertIs(q.screenshotMode, True)
        self.assertEqual([r.split(':', 2)[2] for r in logs.output],
                         ['screenshot mode: the network chip of Home is hidden (test build)'])

    @qt_test
    def test_u2_a_release_package_is_refused(self):
        config = self._config(True)
        with _inputs(True, RELEASE_ID, True):
            q = self._make(config)
        self.assertIs(q.screenshotMode, False)

    @qt_test
    def test_u2b_a_release_build_as_it_is_built_is_refused(self):
        # the release build is the release package AND not debuggable (U2 and U8 each allow one of the two, so that
        # only the other refuses): a refusal that needs both «no» at once lets this build through
        config = self._config(True)
        with _inputs(True, RELEASE_ID, False):
            q = self._make(config)
        self.assertIs(q.screenshotMode, False)

    @qt_test
    def test_u3_the_key_is_read_first_and_only_true_counts(self):
        # (the other inputs allow: only the stored value can refuse)
        for stored in (ABSENT, False, 1, 'true', None):
            with self.subTest(stored=stored):
                config = self._config(stored)
                with _inputs(True, TEST_ID, True) as (pkg, dbg):
                    q = self._make(config)
                self.assertIs(q.screenshotMode, False)
                self.assertEqual((pkg.call_count, dbg.call_count), (0, 0))

    @qt_test
    def test_u4_not_android_is_refused_before_the_package(self):
        config = self._config(True)
        with _inputs(False, TEST_ID, True) as (pkg, dbg):
            q = self._make(config)
        self.assertIs(q.screenshotMode, False)
        self.assertEqual((pkg.call_count, dbg.call_count), (0, 0))

    @qt_test
    def test_u5_every_other_package_is_refused(self):
        for package in ('org.electrum.regtest.electrum', 'org.electrum.electrum', 'app.platurum.test.electrum.x',
                        'app.platurum.test', ''):
            with self.subTest(package=package):
                config = self._config(True)
                with _inputs(True, package, True):
                    q = self._make(config)
                self.assertIs(q.screenshotMode, False)

    @qt_test
    def test_u6_the_key_written_after_the_start_changes_nothing(self):
        # E4: the three inputs allow for the WHOLE cell, so "decided once" is the only reason for False
        config = self._config(ABSENT)
        with _inputs(True, TEST_ID, True):
            q = self._make(config)
            self.assertIs(q.screenshotMode, False)
            config.set_key(KEY, True, save=True)
            self.assertIs(config.get(KEY), True)  # (the key is there now)
            self.assertIs(q.screenshotMode, False)

    @qt_test
    def test_u7_the_key_is_not_a_setting(self):
        config = self._config(ABSENT)
        self.assertNotIn(KEY, config.list_config_vars())

    @qt_test
    def test_u8_a_build_that_is_not_debuggable_is_refused(self):
        config = self._config(True)
        with _inputs(True, TEST_ID, False):
            q = self._make(config)
        self.assertIs(q.screenshotMode, False)


class TestScreenshotModeWriters(_MadeOverAConfig, QETestCase):
    """P-1, P-2: who may turn the mode on — behaviour, no source read. The decision of U is the one writer of the mode,
    and nothing sets it later"""

    @qt_test
    def test_p1_a_release_build_over_a_config_of_raw_keys_all_true_keeps_the_mode_off(self):
        # a release build as it is built; the config answers true for every raw key (one that is not a ConfigVar —
        # the switch is one of them, U7) and passes the ConfigVars through: a second writer of the mode that reads
        # another raw key, or a refusal a release build gets through, turns the mode on here
        config = self._config(True)
        settings = set(config.list_config_vars())
        real_get = config.get

        def get(key, *args, **kwargs):
            return real_get(key, *args, **kwargs) if key in settings else True

        with mock.patch.object(config, 'get', side_effect=get) as asked:
            with _inputs(True, RELEASE_ID, False):
                q = self._make(config)
                self.assertIn(KEY, [c.args[0] if c.args else c.kwargs.get('key') for c in asked.call_args_list])
                self.assertIs(q.screenshotMode, False)

    @qt_test
    def test_p2_the_mode_is_a_constant_property_and_no_method_sets_it(self):
        q = self._make(self._config(ABSENT))
        meta = q.metaObject()
        prop = meta.property(meta.indexOfProperty('screenshotMode'))
        self.assertEqual(prop.name(), 'screenshotMode')
        self.assertEqual((prop.isConstant(), prop.isWritable(), prop.hasNotifySignal()), (True, False, False))
        # (the slots and signals of QEConfig and of its bases; `alwaysAllowScreenshotsChanged` is another setting's)
        names = [bytes(meta.method(i).name()).decode() for i in range(meta.methodCount())]
        self.assertEqual([n for n in names if 'screenshotmode' in n.lower()], [])


# ------------------------------------------------------------------------------------------------------------ scenes

# the driver of the icon themes' scenes, copied; around its one construction of the real QEConfig the three inputs are
# patched as the cell gives them (`android`: absent = a computer, else [package, debuggable])
_ANCHOR = '    config = QEConfig(sc)\n'
_PATCHED = '''    import contextlib as _cl
    from unittest import mock as _mock
    with _cl.ExitStack() as _stack:
        if args.get('android') is not None:
            _stack.enter_context(_mock.patch('electrum.platform.is_android', return_value=True))
            _stack.enter_context(_mock.patch('electrum.util.get_android_package_name',
                                             return_value=args['android'][0]))
            _stack.enter_context(_mock.patch('electrum.util.is_android_debug_apk', return_value=args['android'][1]))
        config = QEConfig(sc)
'''
assert theme_cells._DRIVER.count(_ANCHOR) == 1, 'the driver of test_qml_icon_themes.py changed: see _ANCHOR'
_DRIVER = theme_cells._DRIVER.replace(_ANCHOR, _PATCHED)

_CHIP_ICONS = ['check_circle', 'sync', 'cloud_off', 'warning', 'check', 'info']
SETS = {'d': {name: theme_cells.LEFT_RIGHT for name in theme_cells.SEVEN + ['fx_two'] + _CHIP_ICONS}}

_SCENE = r"""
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
    property var routes: ({})
    function pushPage(a, b) {}
    function pushPageOnRoot(a, b) {}
    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.foreground: m3.surfaceOn

    HomeTab { id: home; anchors.fill: parent }

    function _kids(item) {
        var kids = (item.children || []).slice()
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            kids.push(item.contentItem)
        return kids
    }
    // the chips that are shown, in the order of the tree
    function _chips(item, acc) {
        if (!item || item.visible === false)
            return acc
        if (item.tone !== undefined && item.iconMono !== undefined) {
            acc.push([item.text, item.tone])
            return acc
        }
        var kids = _kids(item)
        for (var i = 0; i < kids.length; i++)
            _chips(kids[i], acc)
        return acc
    }
    // the row of the chips: the parent of the first chip shown (the chips are the children of the row's Flow)
    function _flow(item) {
        if (!item || item.visible === false)
            return null
        if (item.tone !== undefined && item.iconMono !== undefined)
            return item.parent
        var kids = _kids(item)
        for (var i = 0; i < kids.length; i++) {
            var found = _flow(kids[i])
            if (found)
                return found
        }
        return null
    }
    function _r(v) { return Math.round(v * 100) / 100 }
    // every visible item, in the order of the tree: its text (when it has one) and its rectangle in the window
    function _items(item, acc) {
        if (!item || item.visible === false)
            return acc
        var p = item.mapToItem(null, 0, 0)
        acc.push({ text: typeof item.text === 'string' ? item.text : '',
                   r: [_r(p.x), _r(p.y), _r(item.width), _r(item.height)] })
        var kids = _kids(item)
        for (var i = 0; i < kids.length; i++)
            _items(kids[i], acc)
        return acc
    }
    function read() {
        var flow = _flow(home)
        var top = flow ? _r(flow.mapToItem(null, 0, 0).y) : -1
        var all = _items(home, [])
        var texts = all.filter(function(x) { return x.text !== '' }).map(function(x) { return x.text })
        var above = all.filter(function(x) { return x.r[3] > 0 && x.r[1] + x.r[3] <= top && x.r[1] >= 0 })
        return JSON.stringify({ chips: _chips(home, []), flowTop: top, texts: texts, above: above })
    }
}
"""

# the network the scenes give Home: connected, a test network (named regtest by the stub), no lag, one chain tip, no
# proxy, the map's progress without a number (so that the row of chips never wraps, E2)
HOME = {'connected': True, 'lagging': False, 'tips': 1, 'proxy': False, 'testnet': True, 'progress': -1}
# what each scene is: the stored key (or absent) and the device (None = a computer, else [package, debuggable])
CASES = {
    'B1-test-key': (True, [TEST_ID, True]),
    'B2-release-key': (True, [RELEASE_ID, True]),   # debuggable, so that only the package refuses
    'B3-test-no-key': (ABSENT, [TEST_ID, True]),
    'B4-computer-key': (True, None),
    'B6-release-as-built': (True, [RELEASE_ID, False]),   # the release build as it is built
}
DENSITIES = ('1', '3')


class TestScreenshotModeOnHome(theme_cells._Scenes):
    """B1-B6: the real HomeTab over the real QEConfig"""
    SETS = SETS
    SCENE = _SCENE

    @classmethod
    def play(cls, steps, density='1', tz='UTC', settled=True, **args):
        # (theme_cells._Scenes.play with the driver of this file; the module of the icon themes is not touched)
        first = [['settle', 0.4]] if settled else []
        args = dict(args, steps=first + steps, points=theme_cells.POINTS)
        out, _err = icon_cells._subprocess(_DRIVER, [cls.m3, cls.scene, json.dumps(args), theme_cells.ROOT],
                                           env={'QT_SCALE_FACTOR': density, 'TZ': tz})
        if 'error' in out:
            raise AssertionError('scene did not load: ' + out['error'])
        return out['results'][len(first):]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.read = {}
        for name, (stored, android) in CASES.items():
            for density in DENSITIES:
                path = os.path.join(cls.tmp, f'{name}-{density}')
                os.makedirs(path)
                data = {'config_version': 3, 'use_gossip': True}
                if stored is not ABSENT:
                    data[KEY] = stored
                with open(os.path.join(path, 'config'), 'w', encoding='utf-8') as f:
                    json.dump(data, f)
                args = dict(density=density, config='real', path=path, home=HOME)
                if android is not None:
                    args['android'] = android
                cls.read[(name, density)] = cls.play([['call', ['read']], ['said', []]], **args)

    def test_b1_to_b4_the_chips_of_home(self):
        shown = [['Connected', ''], ['regtest', 'tertiary'], ['Gossip', '']]
        hidden = [['Connected', ''], ['Gossip', '']]
        for name, chips in (('B1-test-key', hidden), ('B2-release-key', shown), ('B3-test-no-key', shown),
                            ('B4-computer-key', shown), ('B6-release-as-built', shown)):
            for density in DENSITIES:
                with self.subTest(scene=name, density=density):
                    state, said = self.read[(name, density)]
                    self.assertEqual(state['chips'], chips)
                    self.assertEqual([x for x in said if 'screenshotMode' in x], [])

    def test_b5_nothing_else_of_home_changes(self):
        for density in DENSITIES:
            with self.subTest(density=density):
                (mode, _s1), (plain, _s3) = self.read[('B1-test-key', density)], self.read[('B3-test-no-key', density)]
                # (i) the texts of Home: the same, but the network chip's (the chip and its label both carry it)
                self.assertIn('regtest', plain['texts'])
                self.assertEqual(mode['texts'], [t for t in plain['texts'] if t != 'regtest'])
                # (ii) every visible item above the row of chips (the balance card, HomeTab.qml:129-130, and the row
                # of Receive / Send, :395-434) where it was, and (iii) the row itself starts where it did
                self.assertEqual(mode['above'], plain['above'])
                self.assertIn('Receive', [x['text'] for x in plain['above']])
                self.assertIn('Send', [x['text'] for x in plain['above']])
                self.assertEqual(mode['flowTop'], plain['flowTop'])
                self.assertGreater(plain['flowTop'], 0)  # (the row was found)


# ----------------------------------------------------------------------------------------------------------- linters

ROOT = icon_cells.ROOT
NAMES = ('screenshotMode', '_screenshot_mode', 'SCREENSHOT_MODE_PACKAGE', 'platurum_screenshot_mode')


class TestScreenshotModeReaders(unittest.TestCase):
    """linter (L1, L3): these cells read product files as text"""

    def test_l1_the_switch_is_read_in_one_place(self):
        """linter: the four names in the Python and the QML of electrum/ — in qeconfig.py, and elsewhere only in the
        one `visible:` line of the network chip of Home"""
        hits = {}
        for base, _dirs, files in os.walk(os.path.join(ROOT, 'electrum')):
            for f in files:
                if not f.endswith(('.py', '.qml')):
                    continue
                path = os.path.join(base, f)
                with open(path, encoding='utf-8', errors='replace') as fh:
                    for line in fh:
                        if any(n in line for n in NAMES):
                            hits.setdefault(os.path.relpath(path, ROOT), []).append(line.strip())
        reader = os.path.join('electrum', 'gui', 'qml', 'qeconfig.py')
        self.assertIn(reader, hits)
        del hits[reader]
        self.assertEqual(hits, {os.path.join('electrum', 'gui', 'qml', 'components_m3', 'HomeTab.qml'):
                                ['visible: Network.isTestNet && Config.screenshotMode !== true']})

    def test_l3_the_test_package_is_the_test_builds_and_not_the_releases(self):
        """linter: the package the switch allows is the one the test build is verified to have, and not the
        release build's"""
        def expected(script):
            with open(os.path.join(ROOT, 'contrib', 'platurum', script), encoding='utf-8') as f:
                found = re.findall(r'^EXPECT_PACKAGE=(\S+)$', f.read(), re.M)
            self.assertEqual(len(found), 1, script)
            return found[0]
        from electrum.gui.qml import qeconfig
        self.assertEqual(expected('build-test-apk.sh'), qeconfig.SCREENSHOT_MODE_PACKAGE)
        self.assertNotEqual(expected('build-release-apk.sh'), qeconfig.SCREENSHOT_MODE_PACKAGE)
        self.assertEqual(expected('build-release-apk.sh'), RELEASE_ID)


if __name__ == '__main__':
    unittest.main()
