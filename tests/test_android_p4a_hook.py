"""contrib/android/p4a_hook.py run on a python-for-android dist directory (Platurum face of the Android app).

The dist is the recorded p4a output of tests/fixtures_android/p4a_qt6_dist/ (real files of a build, see its
README), plus the vector drawables that android.add_resources copies into res/drawable/ (the files of
contrib/android/res_platurum/drawable/). The hook runs as p4a runs it: after_apk_build(toolchain) with the dist dir
as the current directory. Expected files are literals written for this test from the plan of track app-face (D5,
D6') and the recorded build, never the hook's own constants; the sticky splash line from the plan of track
launch-frame (D1); the id of the knot's layer and the LaunchMotion provider from the plan of track launch-motion
(D3, D2); the starting window without an animated icon from the owner's look at build v19 (22.11.2026).
"""
import os
import shutil
import tempfile
import unittest
import importlib.util

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(ROOT, 'tests', 'fixtures_android', 'p4a_qt6_dist')
DRAWABLES = os.path.join(ROOT, 'contrib', 'android', 'res_platurum', 'drawable')


def load_hook():
    spec = importlib.util.spec_from_file_location('p4a_hook_under_test', os.path.join(ROOT, 'contrib', 'android', 'p4a_hook.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


EXPECTED_ADAPTIVE_ICON = '''<?xml version="1.0" encoding="utf-8"?>
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@drawable/platurum_icon_background"/>
    <foreground android:drawable="@drawable/platurum_icon_foreground"/>
    <monochrome android:drawable="@drawable/platurum_icon_monochrome"/>
</adaptive-icon>
'''

EXPECTED_SPLASH = '''<?xml version="1.0" encoding="utf-8"?>
<layer-list xmlns:android="http://schemas.android.com/apk/res/android">
    <item>
        <shape android:shape="rectangle">
            <solid android:color="#FF36618E"/>
        </shape>
    </item>
    <item android:id="@+id/platurum_launch_mark" android:width="288dp" android:height="288dp" android:gravity="center"
          android:drawable="@drawable/platurum_icon_foreground"/>
</layer-list>
'''

EXPECTED_APPTHEME_V31 = '''<?xml version="1.0" encoding="utf-8"?>
<resources>
    <style name="AppTheme" parent="@android:style/Theme.Material.NoActionBar">
        <item name="android:windowBackground">@drawable/splash</item>
        <item name="android:windowSplashScreenBackground">#36618E</item>
    </style>
</resources>
'''

# the two lines of the <application> tag, as the recorded manifest has them, after the hook
EXPECTED_ICON_LINES = ('                 android:icon="@mipmap/icon"\n'
                       '                 android:roundIcon="@mipmap/icon_round"\n')

# what '</application>' of the input becomes, as the recorded build has it (tests/fixtures_android/README.md): the
# gossip services (electrum/gui/qml/java_classes/org/electrum/gossip/) before it. The OS runs the JobService only
# if it requires BIND_JOB_SERVICE; GossipSyncService runs in its own process. Then LaunchMotion
# (electrum/gui/qml/java_classes/org/electrum/launch/), a provider not exported, its authority from the applicationId
# that gradle puts in (track launch-motion, plan v1 D2). Then SharedFile (BR-767, track share-copy, plan v1 D2): only an app
# that was granted an address gets in, and the wallet's own process may end while it reads.
EXPECTED_SERVICES_AND_END = '''
        <service android:name="org.electrum.gossip.GossipSyncJobService"
                 android:permission="android.permission.BIND_JOB_SERVICE"
                 android:exported="true" />
        <service android:name="org.electrum.gossip.GossipSyncService"
                 android:process=":gossipsync"
                 android:exported="false" />
        <service android:name="org.electrum.hold.PaymentHoldService"
                 android:foregroundServiceType="dataSync"
                 android:stopWithTask="true"
                 android:exported="false" />
        <service android:name="org.electrum.watch.ChannelWatchJobService"
                 android:permission="android.permission.BIND_JOB_SERVICE"
                 android:exported="true" />
        <service android:name="org.electrum.watch.ChannelWatchService"
                 android:process=":channelwatch"
                 android:exported="false" />
        <provider android:name="org.electrum.launch.LaunchMotion"
                  android:authorities="${applicationId}.launchmotion"
                  android:exported="false" />
        <provider android:name="org.electrum.share.SharedFile"
                  android:authorities="${applicationId}.sharedfile"
                  android:process=":sharedfile"
                  android:grantUriPermissions="true"
                  android:exported="false" />
    </application>'''

# the launcher activity of the recorded manifest (tests/fixtures_android/p4a_qt6_dist): the component the launcher
# and a home screen icon start; an installed build updates onto the same one (track launch-motion, plan v1 D2)
EXPECTED_LAUNCHER_ACTIVITY = '        <activity android:name="org.kivy.android.PythonActivity"\n'
EXPECTED_LAUNCHER_FILTER = '''            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>'''


# the splash meta-data of the activity as the recorded manifest has it, and after the hook: Qt's splash made sticky,
# so that only the app hides it (track launch-frame, plan v1 D1)
EXPECTED_SPLASH_META_IN = ('            <meta-data android:name="android.app.splash_screen_drawable" '
                           'android:resource="@drawable/splash"/>\n')
EXPECTED_SPLASH_META_OUT = EXPECTED_SPLASH_META_IN + (
    '            <meta-data android:name="android.app.splash_screen_sticky" android:value="true"/>\n')

# BR-393 (track build-guards, plan v1 D3): the <application> line of the recorded manifest that says no backup, and after
# the hook the data extraction rules on the next line, at the same indentation
EXPECTED_ALLOW_BACKUP_LINE = '                 android:allowBackup="false"\n'
EXPECTED_BACKUP_LINES = EXPECTED_ALLOW_BACKUP_LINE + (
    '                 android:dataExtractionRules="@xml/platurum_data_extraction_rules"\n')

# the rules file, typed for this test from Android's data extraction rules format (Android 12+, the XML of the manifest
# attribute android:dataExtractionRules): in each section every domain excluded explicitly — a section without rules
# means "back up / transfer everything"
EXPECTED_EXTRACTION_RULES = '''<?xml version="1.0" encoding="utf-8"?>
<data-extraction-rules>
    <cloud-backup>
        <exclude domain="root" path="."/>
        <exclude domain="file" path="."/>
        <exclude domain="database" path="."/>
        <exclude domain="sharedpref" path="."/>
        <exclude domain="external" path="."/>
        <exclude domain="device_root" path="."/>
        <exclude domain="device_file" path="."/>
        <exclude domain="device_database" path="."/>
        <exclude domain="device_sharedpref" path="."/>
    </cloud-backup>
    <device-transfer>
        <exclude domain="root" path="."/>
        <exclude domain="file" path="."/>
        <exclude domain="database" path="."/>
        <exclude domain="sharedpref" path="."/>
        <exclude domain="external" path="."/>
        <exclude domain="device_root" path="."/>
        <exclude domain="device_file" path="."/>
        <exclude domain="device_database" path="."/>
        <exclude domain="device_sharedpref" path="."/>
    </device-transfer>
</data-extraction-rules>
'''
# the domains of that format, typed by hand: the whole list (credential-protected and device-protected storage)
ALL_DOMAINS = {'root', 'file', 'database', 'sharedpref', 'external',
               'device_root', 'device_file', 'device_database', 'device_sharedpref'}


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def tree_bytes(top):
    out = {}
    for root, _dirs, files in os.walk(top):
        for f in files:
            p = os.path.join(root, f)
            with open(p, 'rb') as fh:
                out[os.path.relpath(p, top)] = fh.read()
    return out


def prepare_dist(case):
    """the dist of the fixture in a temporary directory as the hook gets it, the hook loaded, cwd the dist"""
    case.hook = load_hook()
    case.dist = tempfile.mkdtemp(prefix='p4a-dist-')
    case.addCleanup(shutil.rmtree, case.dist)
    shutil.copytree(FIXTURE, case.dist, dirs_exist_ok=True)
    case.res = os.path.join(case.dist, 'src', 'main', 'res')
    # empty when the hook runs (see the fixture README); git keeps no empty directories
    os.makedirs(os.path.join(case.res, 'mipmap-anydpi-v26'))
    for f in os.listdir(DRAWABLES):  # what android.add_resources = contrib/android/res_platurum/drawable:drawable does
        shutil.copy(os.path.join(DRAWABLES, f), os.path.join(case.res, 'drawable', f))
    # directories p4a keeps for itself: the hook must not write there
    for d in (os.path.join('src', 'res_initial', 'drawable'), 'templates'):
        os.makedirs(os.path.join(case.dist, d), exist_ok=True)
        with open(os.path.join(case.dist, d, 'sentinel.txt'), 'w', encoding='utf-8') as f:
            f.write('untouched\n')
    case._cwd = os.getcwd()
    os.chdir(case.dist)
    case.addCleanup(os.chdir, case._cwd)


class TestP4aHook(unittest.TestCase):

    def setUp(self):
        super().setUp()
        prepare_dist(self)

    def _run(self):
        self.hook.after_apk_build(None)

    def test_adaptive_and_round_icon_with_monochrome(self):
        self._run()
        anydpi = os.path.join(self.res, 'mipmap-anydpi-v26')
        self.assertEqual(sorted(os.listdir(anydpi)), ['icon.xml', 'icon_round.xml'])
        self.assertEqual(read(os.path.join(anydpi, 'icon.xml')), EXPECTED_ADAPTIVE_ICON)
        self.assertEqual(read(os.path.join(anydpi, 'icon_round.xml')), EXPECTED_ADAPTIVE_ICON)

    def test_manifest_gets_round_icon_services_and_sticky_splash(self):
        before = read(os.path.join(self.dist, 'src', 'main', 'AndroidManifest.xml'))
        self.assertEqual(before.count(EXPECTED_SPLASH_META_IN), 1)
        self._run()
        manifest = read(os.path.join(self.dist, 'src', 'main', 'AndroidManifest.xml'))
        self.assertEqual(manifest.count('android:roundIcon='), 1)
        self.assertEqual(manifest.count(EXPECTED_ICON_LINES), 1)
        self.assertEqual(manifest.count('<service android:name="org.electrum.gossip.GossipSyncJobService"'), 1)
        self.assertEqual(manifest.count('<service android:name="org.electrum.gossip.GossipSyncService"'), 1)
        self.assertEqual(manifest.count('<service android:name="org.electrum.hold.PaymentHoldService"'), 1)
        self.assertEqual(manifest.count('<service android:name="org.electrum.watch.ChannelWatchJobService"'), 1)
        self.assertEqual(manifest.count('<service android:name="org.electrum.watch.ChannelWatchService"'), 1)
        self.assertEqual(manifest.count('</application>'), 1)
        self.assertEqual(manifest.count('android.app.splash_screen_sticky'), 1)
        self.assertEqual(manifest.count(EXPECTED_SPLASH_META_OUT), 1)
        # the whole manifest: the input with the round icon line, the services block and the sticky splash line of
        # the literals above (never the hook's own constants), attribute by attribute, and nothing else changed
        expected = before.replace('                 android:icon="@mipmap/icon"\n', EXPECTED_ICON_LINES, 1)
        expected = expected.replace('</application>', EXPECTED_SERVICES_AND_END, 1)
        expected = expected.replace(EXPECTED_SPLASH_META_IN, EXPECTED_SPLASH_META_OUT, 1)
        expected = expected.replace(EXPECTED_ALLOW_BACKUP_LINE, EXPECTED_BACKUP_LINES, 1)
        self.assertEqual(manifest, expected)

    def test_refuses_a_manifest_without_the_splash_drawable(self):
        path = os.path.join(self.dist, 'src', 'main', 'AndroidManifest.xml')
        text = read(path)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text.replace(EXPECTED_SPLASH_META_IN, ''))
        with self.assertRaises(AssertionError) as ctx:
            self._run()
        self.assertEqual(str(ctx.exception), "expected exactly one splash_screen_drawable meta-data")

    def test_refuses_a_manifest_that_already_has_a_sticky_splash(self):
        path = os.path.join(self.dist, 'src', 'main', 'AndroidManifest.xml')
        text = read(path)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text.replace(EXPECTED_SPLASH_META_IN, EXPECTED_SPLASH_META_IN +
                                       '            <meta-data android:name="android.app.splash_screen_sticky" '
                                       'android:value="false"/>\n'))
        with self.assertRaises(AssertionError) as ctx:
            self._run()
        self.assertEqual(str(ctx.exception), "the manifest already says splash_screen_sticky")

    def test_refuses_a_splash_drawable_that_shares_its_line(self):
        # the comment before the drawable meta-data and the meta-data on one line: the sticky line would get the
        # comment as its indentation
        path = os.path.join(self.dist, 'src', 'main', 'AndroidManifest.xml')
        text = read(path)
        joined = '            <!-- Splash screen -->\n' + EXPECTED_SPLASH_META_IN
        self.assertEqual(text.count(joined), 1)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text.replace(joined, '            <!-- Splash screen --> ' + EXPECTED_SPLASH_META_IN.lstrip()))
        with self.assertRaises(AssertionError) as ctx:
            self._run()
        self.assertEqual(str(ctx.exception), "the splash_screen_drawable meta-data is not on a line of its own")

    def test_launch_screen_is_brand_blue_with_the_knot(self):
        self._run()
        self.assertEqual(read(os.path.join(self.res, 'drawable', 'splash.xml')), EXPECTED_SPLASH)
        self.assertEqual(read(os.path.join(self.res, 'values-v31', 'apptheme.xml')), EXPECTED_APPTHEME_V31)

    def test_no_animated_icon_in_the_starting_window(self):
        # the starting window shows the still launcher icon on every Android version: with the animated mark as its
        # icon (a values-v34 theme, build v19) Samsung's One UI showed no icon at all (the owner's look, 22.11.2026)
        self._run()
        self.assertEqual(sorted(d for d in os.listdir(self.res) if d.startswith('values')), ['values', 'values-v31'])
        self.assertEqual(read(os.path.join(self.res, 'values-v31', 'apptheme.xml')), EXPECTED_APPTHEME_V31)
        naming = sorted(p for p, data in tree_bytes(self.res).items() if b'windowSplashScreenAnimatedIcon' in data)
        self.assertEqual(naming, [])

    def test_launcher_activity_unchanged(self):
        self._run()
        manifest = read(os.path.join(self.dist, 'src', 'main', 'AndroidManifest.xml'))
        self.assertEqual(manifest.count('<activity '), 2)    # the launcher activity and BiometricActivity
        self.assertEqual(manifest.count(EXPECTED_LAUNCHER_ACTIVITY), 1)
        self.assertEqual(manifest.count(EXPECTED_LAUNCHER_FILTER), 1)
        at = manifest.index(EXPECTED_LAUNCHER_ACTIVITY)
        self.assertLess(at, manifest.index(EXPECTED_LAUNCHER_FILTER))
        self.assertLess(manifest.index(EXPECTED_LAUNCHER_FILTER), manifest.index('</activity>', at))

    def test_refuses_a_manifest_that_already_declares_launch_motion(self):
        path = os.path.join(self.dist, 'src', 'main', 'AndroidManifest.xml')
        text = read(path).replace('</application>', '<provider android:name="org.electrum.launch.LaunchMotion"/>\n'
                                  '</application>')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
        with self.assertRaises(AssertionError) as ctx:
            self._run()
        self.assertEqual(str(ctx.exception), "LaunchMotion already declared?")

    def test_refuses_a_manifest_that_already_declares_shared_file(self):
        path = os.path.join(self.dist, 'src', 'main', 'AndroidManifest.xml')
        text = read(path).replace('</application>', '<provider android:name="org.electrum.share.SharedFile"/>\n'
                                                    '    </application>')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
        with self.assertRaises(AssertionError) as ctx:
            self._run()
        self.assertEqual(str(ctx.exception), "SharedFile already declared?")

    def test_refuses_a_manifest_that_already_declares_the_payment_hold(self):
        path = os.path.join(self.dist, 'src', 'main', 'AndroidManifest.xml')
        text = read(path).replace('</application>', '<service android:name="org.electrum.hold.PaymentHoldService"/>\n'
                                  '</application>')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
        with self.assertRaises(AssertionError) as ctx:
            self._run()
        self.assertEqual(str(ctx.exception), "the payment hold service already declared?")

    def test_refuses_when_the_animated_mark_is_missing(self):
        os.remove(os.path.join(self.res, 'drawable', 'platurum_launch_mark_anim.xml'))
        with self.assertRaises(AssertionError) as ctx:
            self._run()
        self.assertEqual(str(ctx.exception),
                         "platurum_launch_mark_anim.xml missing in res/drawable (android.add_resources of the spec)")

    def test_writes_nothing_into_p4a_own_directories(self):
        before = {d: tree_bytes(os.path.join(self.dist, d)) for d in ('src/res_initial', 'templates')}
        self._run()
        after = {d: tree_bytes(os.path.join(self.dist, d)) for d in ('src/res_initial', 'templates')}
        self.assertEqual(after, before)
        self.assertEqual(after['templates'], {'sentinel.txt': b'untouched\n'})

    def test_refuses_a_splash_of_another_shape(self):
        path = os.path.join(self.res, 'drawable', 'splash.xml')
        with open(path, 'a', encoding='utf-8') as f:
            f.write('<!-- changed upstream -->\n')
        with self.assertRaises(AssertionError) as ctx:
            self._run()
        self.assertEqual(str(ctx.exception), "drawable/splash.xml is not the bootstrap's")

    def test_refuses_when_p4a_wrote_its_own_adaptive_icon(self):
        with open(os.path.join(self.res, 'mipmap-anydpi-v26', 'icon.xml'), 'w', encoding='utf-8') as f:
            f.write('<adaptive-icon/>\n')
        with self.assertRaises(AssertionError) as ctx:
            self._run()
        self.assertEqual(str(ctx.exception), "p4a wrote its own adaptive icon (icon.adaptive_* set in the spec?)")

    def test_refuses_when_a_brand_drawable_is_missing(self):
        os.remove(os.path.join(self.res, 'drawable', 'platurum_icon_monochrome.xml'))
        with self.assertRaises(AssertionError) as ctx:
            self._run()
        self.assertEqual(str(ctx.exception),
                         "platurum_icon_monochrome.xml missing in res/drawable (android.add_resources of the spec)")

    def test_refuses_a_theme_of_another_shape(self):
        path = os.path.join(self.res, 'values', 'apptheme.xml')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(read(path).replace('@drawable/splash', '@drawable/other'))
        with self.assertRaises(AssertionError) as ctx:
            self._run()
        self.assertEqual(str(ctx.exception), "values/apptheme.xml is not the bootstrap's")


class TestP4aHookBuildConfig(unittest.TestCase):
    """BR-640 (track android-490, the coordinator's decision A of 19.12.2026): the rebased p4a (7347c85b) renders
    build.gradle without `buildFeatures { buildConfig = true }`, which its predecessor 09f4e218 wrote (build.tmpl.gradle
    :45-47); the hook puts the block back into the `android {` block, so the APK carries <package>.BuildConfig, which
    electrum/util.py is_android_debug_apk reads at start. The expected block is typed from the old template; the
    fixture's build.gradle is the new p4a's (tests/fixtures_android/README.md)."""

    EXPECTED_BLOCK = 'android {\n    buildFeatures {\n        buildConfig = true\n    }\n\n    namespace '

    def setUp(self):
        super().setUp()
        prepare_dist(self)
        self.path = os.path.join(self.dist, 'build.gradle')

    def test_the_block_is_added_once_and_nothing_else_changes(self):
        before = read(self.path)
        self.assertEqual((0, 1), (before.count('buildFeatures'), before.count('\nandroid {\n')))
        self.hook.after_apk_build(None)
        after = read(self.path)
        self.assertEqual(1, after.count(self.EXPECTED_BLOCK))
        self.assertEqual(before, after.replace('    buildFeatures {\n        buildConfig = true\n    }\n\n', '', 1))

    def _refused(self, text, message):
        with open(self.path, 'w', encoding='utf-8') as f:
            f.write(text)
        with self.assertRaises(AssertionError) as ctx:
            self.hook.after_apk_build(None)
        self.assertEqual(message, str(ctx.exception))
        self.assertEqual(text, read(self.path))

    def test_refuses_two_android_blocks(self):
        text = read(self.path)
        self._refused(text + '\nandroid {\n}\n', "expected exactly one 'android {' block in build.gradle")

    def test_refuses_no_android_block(self):
        self._refused(read(self.path).replace('\nandroid {\n', '\nandroidx {\n'),
                      "expected exactly one 'android {' block in build.gradle")

    def test_refuses_a_build_gradle_that_already_has_build_features(self):
        text = read(self.path).replace('\nandroid {\n', '\nandroid {\n    buildFeatures {\n        aidl = true\n    }\n')
        self._refused(text, 'build.gradle already has buildFeatures')


class TestP4aHookDataExtractionRules(unittest.TestCase):
    """BR-393 (audit A-05, track build-guards plan v1 D3): nothing of the app's data leaves the phone — the hook writes the
    data extraction rules and names them on <application>, next to android:allowBackup="false", which stays"""

    def setUp(self):
        super().setUp()
        prepare_dist(self)

    def _run(self):
        self.hook.after_apk_build(None)

    def _manifest_path(self):
        return os.path.join(self.dist, 'src', 'main', 'AndroidManifest.xml')

    def _rules_path(self):
        return os.path.join(self.res, 'xml', 'platurum_data_extraction_rules.xml')

    def test_the_rules_file(self):
        self.assertFalse(os.path.exists(os.path.join(self.res, 'xml')))
        self._run()
        self.assertEqual(os.listdir(os.path.join(self.res, 'xml')), ['platurum_data_extraction_rules.xml'])
        self.assertEqual(read(self._rules_path()), EXPECTED_EXTRACTION_RULES)

    def test_no_domain_of_either_section_leaves_the_phone(self):
        # the parsed rules, whatever their layout: two sections, each excluding every domain whole, nothing included
        import xml.etree.ElementTree as ET
        self._run()
        root = ET.parse(self._rules_path()).getroot()
        self.assertEqual(root.tag, 'data-extraction-rules')
        self.assertEqual([child.tag for child in root], ['cloud-backup', 'device-transfer'])
        for section in root:
            with self.subTest(section=section.tag):
                self.assertEqual([child.tag for child in section], ['exclude'] * 9)
                self.assertEqual({child.get('domain') for child in section}, ALL_DOMAINS)
                self.assertEqual({child.get('path') for child in section}, {'.'})
                self.assertEqual(dict(section.attrib), {})
        self.assertEqual(root.findall('.//include'), [])

    def test_application_names_the_rules_and_keeps_allow_backup_false(self):
        self._run()
        manifest = read(self._manifest_path())
        self.assertEqual(manifest.count(EXPECTED_BACKUP_LINES), 1)
        self.assertEqual(manifest.count('android:allowBackup='), 1)
        self.assertEqual(manifest.count('android:dataExtractionRules='), 1)
        at = manifest.index(EXPECTED_BACKUP_LINES)
        self.assertLess(manifest.index('<application '), at)
        self.assertLess(at, manifest.index('>', at))

    def test_a_release_build_gets_the_rules_too(self):
        # the fixture is a debug build's manifest; a release build (play, libre, bundle) renders p4a's template line
        # `{% if debug %}android:debuggable="true"{% endif %}` as its indentation alone (the template and the rendered
        # manifest of the release cache's wallet dist, read for review B F1): the hook gives every build kind the rules
        path = self._manifest_path()
        text = read(path)
        debuggable = '                 android:debuggable="true"\n'
        self.assertEqual(text.count(debuggable), 1)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text.replace(debuggable, '                 \n'))
        self._run()
        manifest = read(path)
        self.assertEqual(manifest.count('android:debuggable'), 0)
        self.assertEqual(manifest.count(EXPECTED_BACKUP_LINES), 1)
        self.assertEqual(manifest.count('android:dataExtractionRules='), 1)
        self.assertEqual(read(self._rules_path()), EXPECTED_EXTRACTION_RULES)

    def _refused(self, text, message):
        with open(self._manifest_path(), 'w', encoding='utf-8') as f:
            f.write(text)
        with self.assertRaises(AssertionError) as ctx:
            self._run()
        self.assertEqual(str(ctx.exception), message)
        self.assertFalse(os.path.exists(self._rules_path()))

    def test_refuses_a_manifest_that_allows_backup(self):
        text = read(self._manifest_path())
        self._refused(text.replace(EXPECTED_ALLOW_BACKUP_LINE, '                 android:allowBackup="true"\n'),
                      'expected exactly one android:allowBackup="false" in the manifest')

    def test_refuses_two_allow_backup_anchors(self):
        text = read(self._manifest_path())
        self._refused(text.replace(EXPECTED_ALLOW_BACKUP_LINE, EXPECTED_ALLOW_BACKUP_LINE * 2),
                      'expected exactly one android:allowBackup="false" in the manifest')

    def test_refuses_an_anchor_that_shares_its_line(self):
        text = read(self._manifest_path())
        joined = '                 android:icon="@mipmap/icon"\n' + EXPECTED_ALLOW_BACKUP_LINE
        self.assertEqual(text.count(joined), 1)
        self._refused(text.replace(joined, '                 android:icon="@mipmap/icon" android:allowBackup="false"\n'),
                      'android:allowBackup is not on a line of its own')

    def test_refuses_a_manifest_that_already_has_rules(self):
        text = read(self._manifest_path())
        self._refused(text.replace(EXPECTED_ALLOW_BACKUP_LINE, EXPECTED_ALLOW_BACKUP_LINE +
                                   '                 android:dataExtractionRules="@xml/other"\n'),
                      'the manifest already has dataExtractionRules')

    def test_refuses_when_the_rules_file_exists(self):
        os.makedirs(os.path.join(self.res, 'xml'))
        with open(self._rules_path(), 'w', encoding='utf-8') as f:
            f.write('<data-extraction-rules/>\n')
        with self.assertRaises(AssertionError) as ctx:
            self._run()
        self.assertEqual(str(ctx.exception), 'res/xml/platurum_data_extraction_rules.xml already exists')
        self.assertEqual(read(self._rules_path()), '<data-extraction-rules/>\n')


if __name__ == '__main__':
    unittest.main()
