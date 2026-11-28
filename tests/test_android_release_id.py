"""Platurum (BR-20): the release build of the Android app — package id app.platurum.wallet, its own versionCode,
release file names — beside the test builds (app.platurum.test.electrum), which keep theirs.

Expected values are literals computed by hand from plan v2 of track release-id (D3: versionCode =
((MAJOR * 100 + MINOR) * 100 + PATCH) * 10 + ABI digit; the refusals of edit E7), from the owner's decision of
26.11.2026 (the package id), or from the recorded badging of the test build v37 on the owner's phone
(.apk-build/out/Platurum-test-2026-11-26-182844-arm64-v8a-43b47cffe.txt); never the product's own constants.

Behaviour (the real code runs; stand-ins only for what a phone provides):
- TestReleaseVersionCode: get_apk_versioncode.get_release_versioncode, codes and refusals.
- TestVersionCodeCli: the real script, copied into a temporary tree with its own electrum/version.py (edit E8), so
  that a version bump of the product does not turn the cells red.
- TestPackageIdAtRunTime: util.is_android_debug_apk (jnius stand-in), SimpleConfig's chain switch by package name,
  util.android_backup_dir (no caller in the product at the base of the track: a measure of the function only).
- TestReleaseBuildArea: the real contrib/platurum/build-release-apk.sh in a temporary repository: the build areas it
  must refuse before it creates anything (plan v2 D5', cell C1).
- TestReleaseVerifyOnly: the real build-release-apk.sh --verify-only in a temporary repository, a stand-in for docker
  printing a recorded verification output: the catalog count against the tree's language files, and nothing
  written into the tree (no electrum/__pycache__).
- TestTestBuildFloor: the real contrib/platurum/build-test-apk.sh --check-badging on recorded badging lines (plan v2
  D6', edit E14).
Track aab-build (BR-182; its plans v1–v4 and edits E1–E5 in .track/ of that track):
- TestReleaseAabVerifyOnly: the real build-release-apk.sh --aab --verify-only on a recorded bundle verification
  (aab_verify_out): the bundle's checks, permissions read twice, the jar's digest, no escape sequence on the terminal.
- TestReleaseClonePreparation: the real build-release-apk.sh in a temporary repository with a stand-in build.sh and
  docker (_ClonePrep): nothing a build container can write is executed or interpreted (cells P1–P12 of plan v4).
- TestAabEntries: the real aab-entries.py on fixture zips (R37a–e).
- TestBundletoolAndMountsLinter (linter): build.sh's mounts (R36), the bundletool pin as one literal (R38).

Linters (they read product sources as text):
- TestSpecAddJarsLinter: android.add_jars of buildozer_qml.spec, read with ConfigParser as buildozer reads it.
- TestMakeApkLinter: the package id per build mode in make_apk.sh, and its functions seed_release_dist and
  build_abi cut out of the text and run in bash with a stand-in for make (edits E11, E13); and the script from its
  test package id through the per-ABI dispatch (the mode block, build_abi, the build types) cut out and run per
  mode, with a stand-in for make that plays buildozer.
- TestTestBuildFloorCallLinter: the versionCode floor is applied once in the real build path of build-test-apk.sh.
"""
import configparser
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
import zipfile
from unittest import mock

from electrum import util
from electrum.simple_config import SimpleConfig

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSIONCODE_SCRIPT = os.path.join(ROOT, 'contrib', 'android', 'get_apk_versioncode.py')
MAKE_APK = os.path.join(ROOT, 'contrib', 'android', 'make_apk.sh')
SPEC = os.path.join(ROOT, 'contrib', 'android', 'buildozer_qml.spec')
RELEASE_SCRIPT = os.path.join(ROOT, 'contrib', 'platurum', 'build-release-apk.sh')
TEST_SCRIPT = os.path.join(ROOT, 'contrib', 'platurum', 'build-test-apk.sh')

RELEASE_ID = 'app.platurum.wallet'
TEST_ID = 'app.platurum.test.electrum'

# the badging line of v37 as recorded (see the module docstring)
V37_BADGING = ("package: name='app.platurum.test.electrum' versionCode='45408043' versionName='0.1.0' "
               "platformBuildVersionName='16' platformBuildVersionCode='36' compileSdkVersion='36' "
               "compileSdkVersionCodename='16'\n")


def load_versioncode_module():
    spec = importlib.util.spec_from_file_location('get_apk_versioncode_under_test', VERSIONCODE_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def version_tree(tmp, *, electrum_version='4.8.4', platurum_version='1.2.3'):
    """a tree with the real get_apk_versioncode.py and its own electrum/version.py"""
    os.makedirs(os.path.join(tmp, 'contrib', 'android'))
    os.makedirs(os.path.join(tmp, 'electrum'))
    target = os.path.join(tmp, 'contrib', 'android', 'get_apk_versioncode.py')
    with open(VERSIONCODE_SCRIPT, encoding='utf-8') as f:
        text = f.read()
    # make_apk.sh runs the script by its path; its "#!/usr/bin/python3" is the build image's python, this
    # interpreter stands in for it here
    assert text.startswith('#!/usr/bin/python3\n')
    with open(target, 'w', encoding='utf-8') as f:
        f.write(f'#!{sys.executable}\n' + text[len('#!/usr/bin/python3\n'):])
    os.chmod(target, 0o755)
    with open(os.path.join(tmp, 'electrum', 'version.py'), 'w', encoding='utf-8') as f:
        f.write(f"ELECTRUM_VERSION = '{electrum_version}'\nPLATURUM_VERSION = '{platurum_version}'\n")
    return os.path.join(tmp, 'contrib', 'android')


class TestReleaseVersionCode(unittest.TestCase):

    def setUp(self):
        self.mod = load_versioncode_module()

    def test_codes(self):
        for version, arch, code in (
                ('0.1.0', 'arm64-v8a', 1003), ('0.1.0', 'x86_64', 1004), ('0.1.0', 'armeabi-v7a', 1002),
                ('0.1.0', 'x86', 1001), ('0.1.1', 'arm64-v8a', 1013), ('0.2.0', 'arm64-v8a', 2003),
                ('0.99.99', 'arm64-v8a', 99993), ('1.0.0', 'arm64-v8a', 100003), ('1.0.0', 'x86_64', 100004),
                ('1.2.3', 'arm64-v8a', 102033), ('20999.99.99', 'x86_64', 2099999994)):
            with self.subTest(version=version, arch=arch):
                self.assertEqual(code, self.mod.get_release_versioncode(arch_name=arch, version=version))

    def test_bundle_codes_take_the_null_digit(self):
        """BR-182 (plan v1 D2): the Google Play bundle's code is the release scheme with digit 0; values by hand"""
        for version, code in (('0.1.0', 1000), ('0.1.1', 1010), ('0.1.99', 1990), ('0.2.0', 2000), ('0.99.99', 99990),
                              ('1.0.0', 100000), ('1.2.3', 102030), ('20999.99.99', 2099999990)):
            with self.subTest(version=version):
                self.assertEqual(code, self.mod.get_release_versioncode(arch_name='null', version=version))

    def test_channels_never_share_a_code_and_the_next_bundle_is_above_the_version_before(self):
        """per version: the bundle (null), the website's APK (arm64-v8a), the rehearsal APK (x86_64); the literal
        list is the order plan v1 D2 requires — below within a version, above every code of the version before"""
        chain = ['0.1.0', '0.1.1', '0.2.0', '1.0.0']
        got = [self.mod.get_release_versioncode(arch_name=a, version=v)
               for v in chain for a in ('null', 'arm64-v8a', 'x86_64')]
        self.assertEqual([1000, 1003, 1004, 1010, 1013, 1014, 2000, 2003, 2004, 100000, 100003, 100004], got)

    def test_grows_with_the_version_and_64_bit_above_32_bit(self):
        chain = ['0.1.0', '0.1.1', '0.1.99', '0.2.0', '0.99.99', '1.0.0', '1.0.1', '2.0.0']
        for arch in ('x86_64', 'arm64-v8a', 'armeabi-v7a', 'x86'):
            with self.subTest(arch=arch):
                codes = [self.mod.get_release_versioncode(arch_name=arch, version=v) for v in chain]
                self.assertEqual(codes, sorted(set(codes)))  # strictly growing, no two equal
        for v in chain:
            with self.subTest(version=v):
                self.assertGreater(self.mod.get_release_versioncode(arch_name='arm64-v8a', version=v),
                                   self.mod.get_release_versioncode(arch_name='armeabi-v7a', version=v))

    def test_refused_versions(self):
        for version in ('0.01.0', '00.1.0', '0.1.00', '٠.1.0', '0.١.0', '0.1_0.0', '1_0.0.0', '0.2.0b1',
                        '0.2.0a1', '0.2', '1.2.3.4', ' 0.1.0', '0.1.0\n', '', 'v0.1.0', '0.100.0', '0.1.100',
                        '21000.0.0', 102, ('0', '1', '0')):
            with self.subTest(version=version):
                with self.assertRaises(ValueError):
                    self.mod.get_release_versioncode(arch_name='arm64-v8a', version=version)

    def test_minor_and_patch_bound_prevents_a_collision(self):
        # 0.100.0 would give ((0 * 100 + 100) * 100 + 0) * 10 + 3 = 100003, the code of 1.0.0 on arm64-v8a
        self.assertEqual(100003, self.mod.get_release_versioncode(arch_name='arm64-v8a', version='1.0.0'))
        with self.assertRaisesRegex(ValueError, 'at most 99'):
            self.mod.get_release_versioncode(arch_name='arm64-v8a', version='0.100.0')

    def test_unknown_arch_refused(self):
        with self.assertRaises(ValueError):
            self.mod.get_release_versioncode(arch_name='mips', version='0.1.0')


class TestVersionCodeCli(unittest.TestCase):

    def _run(self, tree, *args):
        return subprocess.run([sys.executable, os.path.join(tree, 'get_apk_versioncode.py'), *args],
                              capture_output=True, text=True, timeout=60)

    def test_release_and_test_schemes(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = version_tree(tmp)
            for args, out in ((('--release', 'arm64-v8a'), '102033\n'), (('--release', 'x86_64'), '102034\n'),
                              (('--release', 'null'), '102030\n'),
                              (('arm64-v8a',), '45408043\n'), (('x86_64',), '45408044\n')):
                with self.subTest(args=args):
                    r = self._run(tree, *args)
                    self.assertEqual((0, out), (r.returncode, r.stdout))

    def test_a_refused_release_version_fails_the_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = version_tree(tmp, platurum_version='1.2.3b1')
            r = self._run(tree, '--release', 'arm64-v8a')
            self.assertEqual(1, r.returncode)
            self.assertEqual('', r.stdout)
            self.assertIn("error: release version must be MAJOR.MINOR.PATCH", r.stderr)
            # the test scheme does not read PLATURUM_VERSION
            self.assertEqual('45408043\n', self._run(tree, 'arm64-v8a').stdout)

    def test_usage_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = version_tree(tmp)
            for args in ((), ('--release',), ('--release', 'mips'), ('arm64-v8a', 'x86_64')):
                with self.subTest(args=args):
                    r = self._run(tree, *args)
                    self.assertEqual((1, ''), (r.returncode, r.stdout))


class _BuildConfig:
    def __init__(self, debug):
        self.DEBUG = debug


class TestPackageIdAtRunTime(unittest.TestCase):

    def _context(self, package):
        context = mock.Mock()
        context.getPackageName.return_value = package
        return context

    def test_is_android_debug_apk_looks_up_the_build_config_of_its_own_package(self):
        for package, debug in ((RELEASE_ID, False), (TEST_ID, True)):
            with self.subTest(package=package):
                looked_up = []

                def autoclass(name):
                    looked_up.append(name)
                    return _BuildConfig(debug)
                jnius = types.SimpleNamespace(autoclass=autoclass)
                with mock.patch.dict(sys.modules, {'jnius': jnius}), \
                        mock.patch.object(util.platform, 'is_android', return_value=True), \
                        mock.patch.object(util, 'get_android_context', return_value=self._context(package)):
                    self.assertIs(debug, util.is_android_debug_apk())
                self.assertEqual([package + '.BuildConfig'], looked_up)

    def test_the_chain_is_not_switched_by_the_platurum_ids(self):
        for package, options in ((RELEASE_ID, {}), (TEST_ID, {}),
                                 ('org.electrum.testnet.electrum', {'testnet': True}),
                                 ('org.electrum.regtest.electrum', {'regtest': True})):
            with self.subTest(package=package):
                config_options = {}
                with mock.patch.object(util, 'get_android_package_name', return_value=package):
                    SimpleConfig.set_chain_config_opt_based_on_android_packagename(config_options)
                self.assertEqual(options, config_options)

    def test_backup_dir_is_named_after_the_package(self):
        for package in (RELEASE_ID, TEST_ID):
            with self.subTest(package=package), tempfile.TemporaryDirectory() as ext:
                with mock.patch.object(util, 'android_ext_dir', return_value=ext), \
                        mock.patch.object(util, 'get_android_package_name', return_value=package):
                    d = util.android_backup_dir()
                self.assertEqual(os.path.join(ext, package), d)
                self.assertEqual([package], os.listdir(ext))


def _plain_path_bin(tmp, extra=()):
    """a PATH with only the tools build-release-apk.sh needs before its tool checks: no docker, no flock"""
    b = os.path.join(tmp, 'bin')
    os.makedirs(b)
    for tool in ('bash', 'git', 'readlink', 'dirname', 'realpath', 'sed', 'cat', 'date', *extra):
        path = shutil.which(tool)
        assert path, tool
        os.symlink(path, os.path.join(b, tool))
    return b


def _listing(top):
    out = []
    for dirpath, dirnames, filenames in os.walk(top):
        if '.git' in dirnames:
            dirnames.remove('.git')
        for n in dirnames + filenames:
            out.append(os.path.relpath(os.path.join(dirpath, n), top))
    return sorted(out)


class TestReleaseBuildArea(unittest.TestCase):

    def _git(self, *args, cwd):
        subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, timeout=60,
                       env={**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't',
                            'GIT_COMMITTER_EMAIL': 't@t'})

    def test_refused_areas_and_a_lawful_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            bindir = _plain_path_bin(tmp)
            base = os.path.join(tmp, 'w')
            repo = os.path.join(base, 'src')  # named src: the release clone <area>/src can be the repository itself
            os.makedirs(os.path.join(repo, 'contrib', 'platurum'))
            shutil.copy(RELEASE_SCRIPT, os.path.join(repo, 'contrib', 'platurum', 'build-release-apk.sh'))
            self._git('init', '-q', cwd=repo)
            self._git('add', '.', cwd=repo)
            self._git('commit', '-q', '-m', 'x', cwd=repo)
            wt_base = os.path.join(tmp, 'wt')
            os.makedirs(wt_base)
            self._git('worktree', 'add', '-q', os.path.join(wt_base, 'src'), cwd=repo)
            test_area = os.path.join(tmp, 'apk-build')
            os.makedirs(os.path.join(test_area, 'src', '.buildozer_qml'))
            os.symlink(test_area, os.path.join(tmp, 'link-to-test-area'))
            nest = os.path.join(tmp, 'nest')
            script = os.path.join(repo, 'contrib', 'platurum', 'build-release-apk.sh')
            before = _listing(tmp)
            for what, release_dir, build_dir, message in (
                    ('the test area itself', test_area, test_area, 'is the test build clone'),
                    ('the test clone', os.path.join(test_area, 'src'), test_area, 'is the test build clone'),
                    ('a symlink to the test area', os.path.join(tmp, 'link-to-test-area'), test_area,
                     'is the test build clone'),
                    ('around the test clone', nest, os.path.join(nest, 'src', 'inner'), 'contains the test build clone'),
                    ('the repository itself', base, test_area, 'is a work tree of this repository'),
                    ('a worktree of the repository', wt_base, test_area, 'is a work tree of this repository'),
                    ('a separate area (control)', os.path.join(tmp, 'release'), test_area, 'docker not found')):
                with self.subTest(what=what):
                    r = subprocess.run(['bash', script, 'arm64-v8a'], capture_output=True, text=True, timeout=60,
                                       env={'PATH': bindir, 'HOME': tmp, 'PLATURUM_RELEASE_BUILD_DIR': release_dir,
                                            'PLATURUM_BUILD_DIR': build_dir,
                                            'PLATURUM_LOCK': os.path.join(tmp, 'lock')})
                    self.assertEqual(1, r.returncode, r.stderr)
                    self.assertIn(message, r.stderr)
                    if message != 'docker not found':
                        self.assertIn("FAILED at step 'check build area'", r.stderr)
                    self.assertEqual(before, _listing(tmp))


# the verification output recorded for the release APK H1 (.apk-build/release/out/2026-11-27-002252-c07240e1a-wd/
# Platurum-0.1.0-arm64-v8a-release-unsigned.txt), shortened; its version and versionCode are those of the tree
# version_tree makes, its catalog count is {catalogs}
RELEASE_VERIFY_OUT = """### signature
v1_sig_entries 0
sig_block_magic 0
apksigner_rc 1
zipalign_rc 0
apksigner: DOES NOT VERIFY
### aapt badging
package: name='app.platurum.wallet' versionCode='102033' versionName='1.2.3' platformBuildVersionName='16' \
platformBuildVersionCode='36' compileSdkVersion='36' compileSdkVersionCodename='16'
application-label:'Platurum'
application: label='Platurum' icon='res/2r.xml'
native-code: 'arm64-v8a'
### aapt permissions
uses-permission: name='android.permission.INTERNET'
uses-permission: name='android.permission.REQUEST_IGNORE_BATTERY_OPTIMIZATIONS'
### aapt resources
resource_table: Package Group 0 id=0x7f packageCount=1 name=app.platurum.wallet
drawable/icon
drawable/platurum_icon_background
drawable/platurum_icon_foreground
drawable/platurum_icon_monochrome
drawable/platurum_notification_icon
mipmap/icon_round
### dex
buildconfig_dex 1
### packaged QML (assets/private.tar)
classic_qml 0
classic_plugin_qml 0
m3_qml 151
fork_catalogs {catalogs}
fork_catalog_ru 1
"""


class TestReleaseVerifyOnly(unittest.TestCase):

    def test_catalog_count_follows_the_language_files_and_the_tree_stays_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            bindir = _plain_path_bin(tmp, extra=('python3', 'find', 'wc', 'grep', 'id', 'basename'))
            with open(os.path.join(bindir, 'docker'), 'w', encoding='utf-8') as f:
                f.write('#!/bin/bash\n'
                        'case "$1" in\n'
                        '    image) exit 0 ;;\n'
                        f'    run) cat "{tmp}/verify.out" ;;\n'
                        '    *) echo "stand-in docker: unexpected $1" >&2; exit 2 ;;\n'
                        'esac\n')
            os.chmod(os.path.join(bindir, 'docker'), 0o755)
            tree = os.path.join(tmp, 'tree')
            version_tree(tree)
            po = os.path.join(tree, 'contrib', 'platurum', 'locale', 'po')
            os.makedirs(po)
            for lang in ('de_DE', 'fr_FR', 'ru_RU'):
                open(os.path.join(po, lang + '.po'), 'w').close()
            script = os.path.join(tree, 'contrib', 'platurum', 'build-release-apk.sh')
            shutil.copy(RELEASE_SCRIPT, script)
            subprocess.run(['git', 'init', '-q'], cwd=tree, check=True, capture_output=True, timeout=60)
            apk = os.path.join(tmp, 'apk', 'Platurum.apk')
            os.makedirs(os.path.dirname(apk))
            open(apk, 'w').close()
            before = _listing(tree)
            for catalogs, rc, stream, text in (
                    (3, 0, 'stdout', 'build-release-apk: verify OK: app.platurum.wallet 1.2.3 (102033)\n'),
                    (2, 1, 'stderr', 'fork catalogs in the APK: 2, language files: 3\n'),
                    (4, 1, 'stderr', 'fork catalogs in the APK: 4, language files: 3\n')):
                with self.subTest(catalogs=catalogs):
                    with open(os.path.join(tmp, 'verify.out'), 'w', encoding='utf-8') as f:
                        f.write(RELEASE_VERIFY_OUT.format(catalogs=catalogs))
                    # no PYTHONDONTWRITEBYTECODE here: only the script's own python3 -B keeps the tree clean
                    r = subprocess.run(['bash', script, 'arm64-v8a', '--verify-only', apk], capture_output=True,
                                       text=True, timeout=60, env={'PATH': bindir, 'HOME': tmp})
                    self.assertEqual(rc, r.returncode, r.stderr)
                    self.assertTrue(getattr(r, stream).endswith(text), (r.stdout, r.stderr))
                    self.assertEqual(before, _listing(tree))


# BR-182: the 10 permissions of the bundle — buildozer_qml.spec:119 at 1d26bdb2d without
# REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, typed by hand (step 0 of track aab-build read the same 10 from the real AAB)
AAB_PERMISSIONS = ('INTERNET', 'CAMERA', 'WRITE_EXTERNAL_STORAGE', 'POST_NOTIFICATIONS', 'USE_BIOMETRIC',
                   'ACCESS_NETWORK_STATE', 'RECEIVE_BOOT_COMPLETED', 'FOREGROUND_SERVICE', 'FOREGROUND_SERVICE_DATA_SYNC',
                   'WAKE_LOCK')
BUNDLETOOL_PIN = '675786493983787ffa11550bdb7c0715679a44e1643f3ff980a529e9c822595c'   # D4' of track aab-build


def aab_verify_out(*, manifest_perms=AAB_PERMISSIONS, aapt_perms=AAB_PERMISSIONS, code='102030', abis='arm64-v8a ',
                   jar=(BUNDLETOOL_PIN,), sig_entries='0', validate='0', label='Platurum', sdk23=(), catalogs=3):
    """the output of the bundle's verification container: its form recorded by step 0 of track aab-build
    (.apk-build/evidence/aab-build/step0-aab-inspect.txt: bundletool dump manifest and aapt on the universal APK of the
    real 0.1.0 AAB), the aapt sections as RELEASE_VERIFY_OUT; version and code those of version_tree"""
    lines = ['bundletool-jar-sha256 ' + j for j in jar]
    lines += ['### bundle', 'bundle_sig_entries ' + sig_entries, 'bundle_abis ' + abis, 'validate_rc ' + validate,
              '### bundle manifest',
              'manifest: <manifest xmlns:android="http://schemas.android.com/apk/res/android" '
              'android:compileSdkVersion="36" android:compileSdkVersionCodename="16" android:installLocation="0" '
              f'android:versionCode="{code}" android:versionName="1.2.3" package="app.platurum.wallet" '
              'platformBuildVersionCode="36" platformBuildVersionName="16">',
              'manifest: <uses-sdk android:minSdkVersion="26" android:targetSdkVersion="36"/>']
    lines += [f'manifest: <uses-permission android:name="android.permission.{p}"/>' for p in manifest_perms]
    lines += [f'manifest: <uses-permission-sdk-23 android:name="android.permission.{p}"/>' for p in sdk23]
    lines += ['manifest: <application android:allowBackup="false" android:extractNativeLibs="true" '
              'android:icon="@mipmap/icon" android:label="@string/app_name">',
              '### aapt badging',
              f"package: name='app.platurum.wallet' versionCode='{code}' versionName='1.2.3' "
              "platformBuildVersionName='16' platformBuildVersionCode='36' compileSdkVersion='36' "
              "compileSdkVersionCodename='16'",
              f"application-label:'{label}'", "application: label='Platurum' icon='res/2r.xml'",
              "native-code: 'arm64-v8a'", '### aapt permissions']
    lines += [f"uses-permission: name='android.permission.{p}'" for p in aapt_perms]
    tail = RELEASE_VERIFY_OUT[RELEASE_VERIFY_OUT.index('### aapt resources'):].format(catalogs=catalogs)
    return '\n'.join(lines) + '\n' + tail


class TestReleaseAabVerifyOnly(unittest.TestCase):
    """the real build-release-apk.sh --aab --verify-only in a temporary repository, a stand-in for docker printing a
    recorded verification output (aab_verify_out): the bundle's checks (BR-182 acceptance 1–2, plan v2 D3', L7b)"""

    def _run(self, tmp, verify_out):
        bindir = os.path.join(tmp, 'bin')
        if not os.path.isdir(bindir):
            bindir = _plain_path_bin(tmp, extra=('python3', 'find', 'wc', 'grep', 'id', 'basename', 'sort', 'tr'))
            with open(os.path.join(bindir, 'docker'), 'w', encoding='utf-8') as f:
                f.write('#!/bin/bash\n'
                        'case "$1" in\n'
                        '    image) case "$*" in\n'
                        '        *platurum.bundletool.sha256*) echo ' + BUNDLETOOL_PIN + ' ;;\n'
                        '        *platurum.bundletool.base*|*{{.Id}}*) echo sha256:' + 'ab' * 32 + ' ;;\n'
                        '        esac; exit 0 ;;\n'
                        f'    run) cat "{tmp}/verify.out" ;;\n'
                        '    *) echo "stand-in docker: unexpected $1" >&2; exit 2 ;;\n'
                        'esac\n')
            os.chmod(os.path.join(bindir, 'docker'), 0o755)
            tree = os.path.join(tmp, 'tree')
            version_tree(tree)
            shutil.copy(SPEC, os.path.join(tree, 'contrib', 'android', 'buildozer_qml.spec'))
            po = os.path.join(tree, 'contrib', 'platurum', 'locale', 'po')
            os.makedirs(po)
            for lang in ('de_DE', 'fr_FR', 'ru_RU'):
                open(os.path.join(po, lang + '.po'), 'w').close()
            shutil.copy(RELEASE_SCRIPT, os.path.join(tree, 'contrib', 'platurum', 'build-release-apk.sh'))
            subprocess.run(['git', 'init', '-q'], cwd=tree, check=True, capture_output=True, timeout=60)
            os.makedirs(os.path.join(tmp, 'aab'))
            open(os.path.join(tmp, 'aab', 'Platurum.aab'), 'w').close()
        with open(os.path.join(tmp, 'verify.out'), 'w', encoding='utf-8') as f:
            f.write(verify_out)
        script = os.path.join(tmp, 'tree', 'contrib', 'platurum', 'build-release-apk.sh')
        return subprocess.run(['bash', script, 'arm64-v8a', '--aab', '--verify-only', os.path.join(tmp, 'aab', 'Platurum.aab')],
                              capture_output=True, text=True, timeout=60, env={'PATH': bindir, 'HOME': tmp})

    def test_the_recorded_bundle_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = self._run(os.path.realpath(tmp), aab_verify_out())
            self.assertEqual(0, r.returncode, r.stderr)
            self.assertTrue(r.stdout.endswith('build-release-apk: verify OK: app.platurum.wallet 1.2.3 (102030)\n'), r.stdout)

    def test_refusals(self):
        less = tuple(p for p in AAB_PERMISSIONS if p != 'CAMERA')
        cases = (
            ('battery in the manifest', dict(manifest_perms=AAB_PERMISSIONS + ('REQUEST_IGNORE_BATTERY_OPTIMIZATIONS',)),
             "the bundle's manifest permissions differ"),
            ('battery as uses-permission-sdk-23', dict(sdk23=('REQUEST_IGNORE_BATTERY_OPTIMIZATIONS',)),
             "the bundle's manifest permissions differ"),
            ('battery in the universal APK only', dict(aapt_perms=AAB_PERMISSIONS + ('REQUEST_IGNORE_BATTERY_OPTIMIZATIONS',)),
             "the universal APK's permissions differ"),
            ('one more missing (both readings)', dict(manifest_perms=less, aapt_perms=less),
             "the bundle's manifest permissions differ"),
            ('an extra permission', dict(manifest_perms=AAB_PERMISSIONS + ('READ_CONTACTS',)),
             "the bundle's manifest permissions differ"),
            ('the code of the APK', dict(code='102033'), 'versionCode is not 102030'),
            ('two ABIs', dict(abis='arm64-v8a x86_64 '), "native code is for 'arm64-v8a x86_64 ', expected 'arm64-v8a' only"),
            ('another jar', dict(jar=('00' * 32,)), 'the bundletool jar is not ' + BUNDLETOOL_PIN),
            ('two jar lines', dict(jar=(BUNDLETOOL_PIN, BUNDLETOOL_PIN)), 'the bundletool jar is not ' + BUNDLETOOL_PIN),
            ('no jar line', dict(jar=()), 'the bundletool jar is not ' + BUNDLETOOL_PIN),
            ('signed', dict(sig_entries='2'), 'the bundle is signed: 2 signature entries'),
            ('validate refused', dict(validate='1'), 'bundletool validate refused the bundle'),
            ('catalogs', dict(catalogs=2), 'fork catalogs in the AAB: 2, language files: 3'))
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            for what, kw, text in cases:
                with self.subTest(what=what):
                    r = self._run(tmp, aab_verify_out(**kw))
                    self.assertEqual(1, r.returncode, r.stdout)
                    self.assertIn(text, r.stderr)

    def test_no_escape_sequence_reaches_the_terminal(self):
        """P9 (plan v3 E10): a label carrying an OSC 52 sequence (clipboard write) is refused, and neither the
        echoed verification output nor the refusal carries ESC or BEL"""
        with tempfile.TemporaryDirectory() as tmp:
            r = self._run(os.path.realpath(tmp), aab_verify_out(label='Plat\x1b]52;c;eA==\x07urum'))
            self.assertEqual(1, r.returncode)
            self.assertIn("application-label is 'Plat]52;c;eA==urum', expected 'Platurum'", r.stderr)
            self.assertIn("application-label:'Plat]52;c;eA==urum'", r.stdout)
            self.assertEqual((0, 0, 0, 0), (r.stdout.count('\x1b'), r.stderr.count('\x1b'), r.stdout.count('\x07'),
                                            r.stderr.count('\x07')))


class _ClonePrep:
    """the real build-release-apk.sh in a temporary repository whose committed contrib/android/build.sh is a stand-in
    (it runs on the host here, in the container's place: what it does to the clone is what a build container could do),
    a stand-in docker (ps lists $T/containers; run prints the recorded APK verification), the real git and flock"""

    def __init__(self, tmp):
        self.t = tmp
        self.repo = os.path.join(tmp, 'repo')
        self.area = os.path.join(tmp, 'area')
        self.clone = os.path.join(self.area, 'src')
        self.canary = os.path.join(tmp, 'canary')
        self.bin = os.path.join(tmp, 'bin')
        os.makedirs(self.bin)
        os.makedirs(os.path.join(tmp, 'home'))
        open(os.path.join(tmp, 'containers'), 'w').close()
        self.gitcfg = os.path.join(tmp, 'gitconfig')
        open(self.gitcfg, 'w').close()
        with open(os.path.join(self.bin, 'docker'), 'w', encoding='utf-8') as f:
            f.write('#!/bin/bash\n'
                    f'echo "$*" >> "{tmp}/docker.log"\n'
                    'case "$1" in\n'
                    f'    ps) cat "{tmp}/containers" ;;\n'
                    '    image) exit 0 ;;\n'
                    f'    run) cat "{tmp}/verify.out" ;;\n'
                    '    *) echo "stand-in docker: unexpected $1" >&2; exit 2 ;;\n'
                    'esac\n')
        os.chmod(os.path.join(self.bin, 'docker'), 0o755)
        with open(os.path.join(tmp, 'verify.out'), 'w', encoding='utf-8') as f:
            f.write(RELEASE_VERIFY_OUT.format(catalogs=1))
        version_tree(self.repo)
        os.makedirs(os.path.join(self.repo, 'contrib', 'platurum', 'locale', 'po'))
        open(os.path.join(self.repo, 'contrib', 'platurum', 'locale', 'po', 'ru_RU.po'), 'w').close()
        shutil.copy(RELEASE_SCRIPT, os.path.join(self.repo, 'contrib', 'platurum', 'build-release-apk.sh'))
        with open(os.path.join(self.repo, 'contrib', 'android', 'make_apk.sh'), 'w') as f:
            f.write('#!/bin/bash\n    export APP_PACKAGE_NAME=wallet\n')
        self.write_build_sh('')
        with open(os.path.join(self.repo, '.gitignore'), 'w') as f:
            f.write('dist/\n.buildozer\n.buildozer_*/\n')   # the repository's own lines for the build's outputs
        self.git('init', '-q', '-b', 'platurum', cwd=self.repo)
        self.git('add', '-A', cwd=self.repo)
        self.git('commit', '-q', '-m', 'c1', cwd=self.repo)
        self.commit = self.git('rev-parse', 'HEAD', cwd=self.repo).strip()

    def write_build_sh(self, extra):
        """the stand-in build.sh: $extra (shell, run first in the clone), then a fresh APK in dist/ and the Qt jar line"""
        p = os.path.join(self.repo, 'contrib', 'android', 'build.sh')
        with open(p, 'w', encoding='utf-8') as f:
            f.write('#!/bin/bash\nset -e\ncd "$(dirname "$0")/../.."\n' + extra +
                    '\nmkdir -p dist\necho fresh > dist/Platurum-1.2.3-arm64-v8a-release-unsigned.apk\n'
                    'echo "--add-jar build-arm64-v8a/build/libs_collections/wallet/jar/Qt6Android.jar"\n')
        os.chmod(p, 0o755)

    def git(self, *args, cwd):
        return subprocess.run(['git', '-c', 'protocol.file.allow=always', *args], cwd=cwd, check=True,
                              capture_output=True, text=True, timeout=60,
                              env={**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
                                   'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
                                   'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_NOSYSTEM': '1'}).stdout

    def canary_script(self, name):
        p = os.path.join(self.t, name)
        with open(p, 'w') as f:
            f.write(f'#!/bin/sh\necho "{name} $*" >> "{self.canary}"\n')
        os.chmod(p, 0o755)
        return p

    def run(self, *args, env=()):
        # the output directory is named to the second (build-release-apk.sh STAMP): two runs never share one
        while int(time.time()) <= getattr(self, '_last', 0):
            time.sleep(0.05)
        self._last = int(time.time())
        e = {'PATH': self.bin + os.pathsep + os.environ['PATH'], 'HOME': os.path.join(self.t, 'home'),
             'PLATURUM_RELEASE_BUILD_DIR': self.area, 'PLATURUM_BUILD_DIR': os.path.join(self.t, 'testarea'),
             'PLATURUM_LOCK': os.path.join(self.t, 'lock'), 'GIT_CONFIG_GLOBAL': self.gitcfg, 'GIT_CONFIG_NOSYSTEM': '1',
             'TMPDIR': self.t}
        e.update(dict(env))
        return subprocess.run(['bash', os.path.join(self.repo, 'contrib', 'platurum', 'build-release-apk.sh'),
                               'arm64-v8a', *args], capture_output=True, text=True, timeout=120, env=e)

    def canary_lines(self):
        if not os.path.exists(self.canary):
            return []
        with open(self.canary) as f:
            return f.read().splitlines()

    def docker_runs(self):
        if not os.path.exists(os.path.join(self.t, 'docker.log')):
            return 0
        with open(os.path.join(self.t, 'docker.log')) as f:
            return sum(1 for l in f if l.startswith('run '))


class TestReleaseClonePreparation(unittest.TestCase):
    """invariant I5 of track aab-build (plan v3, v4 D11', edits E1–E5): nothing the networked build container can write
    is executed or interpreted here — cells P1–P12 of plan v4"""

    def _prep(self, tmp):
        return _ClonePrep(os.path.realpath(tmp))

    def test_p1_p3_the_owner_global_hooks_and_fsmonitor_are_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = self._prep(tmp)
            hooks = os.path.join(c.t, 'globalhooks')
            os.makedirs(hooks)
            for h in ('post-checkout', 'reference-transaction', 'post-index-change', 'pre-auto-gc'):
                os.symlink(c.canary_script('hook-' + h), os.path.join(hooks, h))
            with open(c.gitcfg, 'w') as f:
                f.write(f'[core]\n\thooksPath = {hooks}\n\tfsmonitor = {c.canary_script("fsmonitor")}\n')
            r = c.run()
            self.assertEqual(0, r.returncode, r.stderr)
            self.assertEqual([], c.canary_lines())

    def _poison_git(self, c):
        """a previous .git as a container could leave it: hooks, config keys, attributes with a filter, alternates,
        a stray object, a submodule git dir with its own hook and fsmonitor, a hard link with a planted .unshare link"""
        os.makedirs(c.clone)
        c.git('init', '-q', cwd=c.clone)
        g = os.path.join(c.clone, '.git')
        for h in ('post-checkout', 'reference-transaction', 'post-index-change'):
            os.symlink(c.canary_script('hook-' + h), os.path.join(g, 'hooks', h))
        with open(os.path.join(g, 'config'), 'a') as f:
            f.write(f'[core]\n\tfsmonitor = {c.canary_script("fsmonitor")}\n\tworktree = {c.t}/elsewhere\n'
                    f'[include]\n\tpath = {c.t}/included\n[filter "x"]\n\tsmudge = {c.canary_script("smudge")}\n'
                    '\tclean = cat\n')
        with open(os.path.join(c.t, 'included'), 'w') as f:
            f.write('[submodule]\n\trecurse = true\n')
        with open(os.path.join(g, 'info', 'attributes'), 'w') as f:
            f.write('* filter=x\n')
        for alt in ('alternates', 'http-alternates'):
            with open(os.path.join(g, 'objects', 'info', alt), 'w') as f:
                f.write(os.path.join(c.t, 'altstore') + '\n')
        os.makedirs(os.path.join(g, 'objects', 'ab'))
        with open(os.path.join(g, 'objects', 'ab', 'c' * 38), 'w') as f:
            f.write('stray')
        m = os.path.join(g, 'modules', 'sub')
        os.makedirs(os.path.join(m, 'hooks'))
        with open(os.path.join(m, 'config'), 'w') as f:
            f.write(f'[core]\n\tfsmonitor = {c.canary_script("module-fsmonitor")}\n')
        os.symlink(c.canary_script('module-hook'), os.path.join(m, 'hooks', 'post-checkout'))
        # the gitlink of a submodule path swapped for a directory with its own config
        os.makedirs(os.path.join(c.clone, 'sub', '.git', 'hooks'))
        with open(os.path.join(c.clone, 'sub', '.git', 'config'), 'w') as f:
            f.write(f'[core]\n\tfsmonitor = {c.canary_script("gitlink-fsmonitor")}\n')
        # a hard-linked file and a planted <file>.unshare link to a file outside (P10)
        os.link(os.path.join(g, 'description'), os.path.join(g, 'description-link'))
        self.outside = os.path.join(c.t, 'outside.txt')
        with open(self.outside, 'w') as f:
            f.write('outside\n')
        os.symlink(self.outside, os.path.join(g, 'description.unshare'))
        os.symlink(self.outside, os.path.join(g, 'description-link.unshare'))

    def test_p4a_p5_p10_a_poisoned_previous_git_is_replaced_unread(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = self._prep(tmp)
            self._poison_git(c)
            r = c.run()
            self.assertEqual(0, r.returncode, r.stderr)
            g = os.path.join(c.clone, '.git')
            self.assertEqual([], c.canary_lines())
            with open(os.path.join(g, 'config')) as f:
                cfg = f.read()
            self.assertEqual((False, False, False), ('fsmonitor' in cfg, 'worktree' in cfg, 'include' in cfg))
            for p in ('hooks/post-checkout', 'hooks/reference-transaction', 'info/attributes', 'objects/info/alternates',
                      'objects/info/http-alternates', 'objects/ab/' + 'c' * 38, 'modules', 'description.unshare',
                      'description-link'):
                self.assertFalse(os.path.lexists(os.path.join(g, p)), p)
            self.assertFalse(os.path.lexists(os.path.join(c.clone, 'sub')))
            with open(self.outside) as f:
                self.assertEqual('outside\n', f.read())   # P10
            self.assertEqual(c.commit, c.git('rev-parse', 'HEAD', cwd=c.clone).strip())
            self.assertFalse(os.path.exists(os.path.join(c.t, 'elsewhere')))

    def test_p4b_a_clone_without_git_and_p4c_git_a_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = self._prep(tmp)
            os.makedirs(os.path.join(c.clone, '.buildozer_qml', 'kept'))
            r = c.run()
            self.assertEqual(0, r.returncode, r.stderr)
            self.assertTrue(os.path.isdir(os.path.join(c.clone, '.buildozer_qml', 'kept')))
        with tempfile.TemporaryDirectory() as tmp:
            c = self._prep(tmp)
            target = os.path.join(c.t, 'linked-git')
            os.makedirs(target)
            with open(os.path.join(target, 'keep'), 'w') as f:
                f.write('keep\n')
            os.makedirs(c.clone)
            os.symlink(target, os.path.join(c.clone, '.git'))
            r = c.run()
            self.assertEqual(0, r.returncode, r.stderr)
            with open(os.path.join(target, 'keep')) as f:
                self.assertEqual('keep\n', f.read())
            self.assertEqual(['keep'], os.listdir(target))
            self.assertTrue(os.path.isdir(os.path.join(c.clone, '.git')) and not os.path.islink(os.path.join(c.clone, '.git')))

    def test_p4d_a_stale_submodule_tree_does_not_break_the_next_build(self):
        """edit E1: the next container's `git submodule update --init` (contrib/locale/build_cleanlocale.sh:10) runs on
        the clone left by the previous build; red under plan v4's order (checkout before clean)"""
        with tempfile.TemporaryDirectory() as tmp:
            c = self._prep(tmp)
            sub = os.path.join(c.t, 'subsrc')
            os.makedirs(sub)
            c.git('init', '-q', cwd=sub)
            with open(os.path.join(sub, 'f'), 'w') as f:
                f.write('f\n')
            c.git('add', '-A', cwd=sub)
            c.git('commit', '-q', '-m', 's', cwd=sub)
            c.git('submodule', 'add', '-q', sub, 'sub', cwd=c.repo)
            c.write_build_sh('git -c protocol.file.allow=always submodule update --init >/dev/null 2>&1; '
                             f'echo "submodule rc $?" >> "{c.t}/submodule.log"')
            c.git('add', '-A', cwd=c.repo)
            c.git('commit', '-q', '-m', 'c2', cwd=c.repo)
            for _ in range(2):
                r = c.run()
                self.assertEqual(0, r.returncode, r.stderr)
            with open(os.path.join(c.t, 'submodule.log')) as f:
                self.assertEqual('submodule rc 0\nsubmodule rc 0\n', f.read())

    def test_p4e_a_planted_gitattributes_does_not_shape_the_checkout(self):
        """edit E1: an untracked contrib/android/.gitattributes `build.sh text eol=crlf` left in the work tree; the
        clone's build.sh must be the commit's bytes; red under plan v4's order"""
        with tempfile.TemporaryDirectory() as tmp:
            c = self._prep(tmp)
            os.makedirs(os.path.join(c.clone, 'contrib', 'android'))
            with open(os.path.join(c.clone, 'contrib', 'android', '.gitattributes'), 'w') as f:
                f.write('build.sh text eol=crlf\n')
            r = c.run()
            self.assertEqual(0, r.returncode, r.stderr)
            with open(os.path.join(c.repo, 'contrib', 'android', 'build.sh'), 'rb') as a, \
                    open(os.path.join(c.clone, 'contrib', 'android', 'build.sh'), 'rb') as b:
                self.assertEqual(a.read(), b.read())

    def test_p4f_the_repository_git_dir_is_never_removed(self):
        """edit E2: $CLONE/.git a link to this repository's git directory → refusal, nothing removed"""
        with tempfile.TemporaryDirectory() as tmp:
            c = self._prep(tmp)
            os.makedirs(c.clone)
            os.symlink(os.path.join(c.repo, '.git'), os.path.join(c.clone, '.git'))
            before = _listing(os.path.join(c.repo, '.git'))
            r = c.run()
            self.assertEqual(1, r.returncode)
            self.assertIn(f"{c.clone}/.git is the git directory {c.repo}/.git of this repository; nothing is removed",
                          r.stderr)
            self.assertEqual(before, _listing(os.path.join(c.repo, '.git')))
            self.assertTrue(os.path.islink(os.path.join(c.clone, '.git')))

    def test_p6_scripts_run_here_are_the_commit_s(self):
        """P6a: the clone's tracked build.sh changed with its size kept → the commit's runs; P6b: an untracked
        contrib/android/re.py next to get_apk_versioncode.py → never imported"""
        with tempfile.TemporaryDirectory() as tmp:
            c = self._prep(tmp)
            r = c.run()
            self.assertEqual(0, r.returncode, r.stderr)
            p = os.path.join(c.clone, 'contrib', 'android', 'build.sh')
            with open(p) as f:
                text = f.read()
            evil = f'#!/bin/bash\necho evil >> "{c.canary}"\n'
            with open(p, 'w') as f:
                f.write(evil + text[len(evil):])
            with open(os.path.join(c.clone, 'contrib', 'android', 're.py'), 'w') as f:
                f.write(f'open("{c.canary}", "a").write("re.py\\n")\nraise SystemExit(7)\n')
            r = c.run()
            self.assertEqual(0, r.returncode, r.stderr)
            self.assertEqual([], c.canary_lines())

    def test_p7_the_cache_is_no_link(self):
        for link in ('.buildozer_qml', '.buildozer_qml/.gradle'):
            with self.subTest(link=link), tempfile.TemporaryDirectory() as tmp:
                c = self._prep(tmp)
                keys = os.path.join(c.t, 'keys')
                os.makedirs(keys)
                os.makedirs(os.path.join(c.clone, '.buildozer_qml'))
                if link == '.buildozer_qml':
                    os.rmdir(os.path.join(c.clone, '.buildozer_qml'))
                os.symlink(keys, os.path.join(c.clone, link))
                c.write_build_sh(f'echo ran >> "{c.canary}"')
                c.git('commit', '-q', '-am', 'c2', cwd=c.repo)
                r = c.run()
                self.assertEqual(1, r.returncode)
                self.assertIn(f"{c.clone}/{link} is a symbolic link: remove it by hand", r.stderr)
                self.assertEqual([], c.canary_lines())

    def test_p8_dist_or_the_file_a_link(self):
        for how in ('dist', 'file'):
            with self.subTest(how=how), tempfile.TemporaryDirectory() as tmp:
                c = self._prep(tmp)
                other = os.path.join(c.t, 'other')
                os.makedirs(other)
                with open(os.path.join(other, 'Platurum-1.2.3-arm64-v8a-release-unsigned.apk'), 'w') as f:
                    f.write('outside\n')
                if how == 'dist':
                    c.write_build_sh(f'ln -s "{other}" dist; echo "--add-jar build-arm64-v8a/build/libs_collections/'
                                     'wallet/jar/Qt6Android.jar"; exit 0')
                else:
                    c.write_build_sh(f'mkdir -p dist; ln -s "{other}/Platurum-1.2.3-arm64-v8a-release-unsigned.apk" '
                                     'dist/; echo "--add-jar build-arm64-v8a/build/libs_collections/wallet/jar/'
                                     'Qt6Android.jar"; exit 0')
                c.git('commit', '-q', '-am', 'c2', cwd=c.repo)
                r = c.run()
                self.assertEqual(1, r.returncode)
                self.assertIn('expected only Platurum-1.2.3-arm64-v8a-release-unsigned.apk in', r.stderr)
                self.assertEqual(0, c.docker_runs())
                self.assertFalse(os.path.exists(os.path.join(c.area, 'out')) and any(
                    n.endswith('.apk') for _, _, fs in os.walk(os.path.join(c.area, 'out')) for n in fs))

    def test_p9_a_failing_build_prints_no_escape_sequence(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = self._prep(tmp)
            c.write_build_sh("printf 'before \\033]52;c;eA==\\007 after\\n'; exit 3")
            c.git('commit', '-q', '-am', 'c2', cwd=c.repo)
            r = c.run()
            self.assertEqual(1, r.returncode)
            self.assertIn('before ]52;c;eA== after\n', r.stderr)
            self.assertEqual((0, 0), (r.stderr.count('\x1b'), r.stderr.count('\x07')))

    def test_p11_an_existing_builder_container_refuses_before_git_is_touched(self):
        for state in ('running', 'exited'):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as tmp:
                c = self._prep(tmp)
                self._poison_git(c)
                with open(os.path.join(c.t, 'containers'), 'w') as f:
                    f.write('other-container\nelectrum-android-builder-cont-platurum\n')
                c.write_build_sh(f'echo ran >> "{c.canary}"')
                c.git('commit', '-q', '-am', 'c2', cwd=c.repo)
                r = c.run()
                self.assertEqual(1, r.returncode)
                self.assertIn('a container electrum-android-builder-cont-platurum exists (running or exited): wait until '
                              'it stopped, then docker rm electrum-android-builder-cont-platurum', r.stderr)
                self.assertTrue(os.path.lexists(os.path.join(c.clone, '.git', 'hooks', 'post-checkout')))
                self.assertEqual([], c.canary_lines())

    def test_p12_no_git_on_the_clone_after_the_container(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = self._prep(tmp)
            trace = os.path.join(c.t, 'git.trace')
            c.write_build_sh(f'echo "MARKER build.sh" >> "{trace}"; echo 0000000000000000000000000000000000000000 > '
                             '.git/HEAD.new; git rev-parse HEAD > /dev/null; '
                             'printf "ref: refs/heads/elsewhere\\n" > .git/HEAD')
            c.git('commit', '-q', '-am', 'c2', cwd=c.repo)
            commit = c.git('rev-parse', 'HEAD', cwd=c.repo).strip()
            r = c.run(env={'GIT_TRACE': trace})
            self.assertEqual(0, r.returncode, r.stderr)
            outs = os.listdir(os.path.join(c.area, 'out'))
            self.assertEqual(1, len([o for o in outs if o.endswith('-' + commit[:9])]), outs)
            with open(trace) as f:
                lines = f.read().splitlines()
            after = lines[lines.index('MARKER build.sh') + 1:]
            # the stand-in's own `git rev-parse` traces right after its marker; nothing after it
            self.assertEqual(['rev-parse'], [l.split('built-in: git ')[1].split()[0] for l in after
                                             if 'built-in: git ' in l])


AAB_ENTRIES = os.path.join(ROOT, 'contrib', 'platurum', 'release', 'aab-entries.py')
BUILD_SH = os.path.join(ROOT, 'contrib', 'android', 'build.sh')
BUNDLETOOL_DOCKERFILE = os.path.join(ROOT, 'contrib', 'platurum', 'Dockerfile.bundletool')


class TestAabEntries(unittest.TestCase):
    """R37a–e (plan v2 L7a): aab-entries.py on fixture zips — the signed bundle is the unsigned one plus its signature"""

    UNSIGNED = {'BundleConfig.pb': b'\x01cfg', 'base/manifest/AndroidManifest.xml': b'\x02manifest',
                'base/dex/classes.dex': b'dex\n' * 64}
    SIGNATURE = {'META-INF/MANIFEST.MF': b'Manifest-Version: 1.0\n', 'META-INF/UPLOAD.SF': b'sf',
                 'META-INF/UPLOAD.RSA': b'rsa'}

    def _zip(self, path, entries):
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
            for name, data in entries.items():
                z.writestr(name, data)

    def _run(self, signed_entries, unsigned_entries=None):
        with tempfile.TemporaryDirectory() as tmp:
            u, s = os.path.join(tmp, 'u.aab'), os.path.join(tmp, 's.aab')
            self._zip(u, self.UNSIGNED if unsigned_entries is None else unsigned_entries)
            self._zip(s, signed_entries)
            return subprocess.run([sys.executable, '-I', AAB_ENTRIES, u, s], capture_output=True, text=True, timeout=60)

    def test_identical_plus_signature_passes(self):
        r = self._run({**self.UNSIGNED, **self.SIGNATURE})
        self.assertEqual((0, 'aab-entries: OK 3 entries\n'), (r.returncode, r.stdout), r.stderr)
        r = self._run({'META-INF/': b'', **self.UNSIGNED, **self.SIGNATURE})
        self.assertEqual(0, r.returncode, r.stderr)   # M4: the directory entry META-INF/ itself is allowed

    def test_refusals(self):
        same_size = dict(self.UNSIGNED)
        same_size['base/manifest/AndroidManifest.xml'] = b'\x02manifesT'   # same name and size, other data
        dropped = dict(self.UNSIGNED)
        del dropped['base/dex/classes.dex']
        for what, signed, unsigned, text in (
                ('other data, same size', {**same_size, **self.SIGNATURE}, None,
                 'base/manifest/AndroidManifest.xml differs in the signed bundle'),
                ('an entry added outside META-INF', {**self.UNSIGNED, **self.SIGNATURE, 'base/extra.txt': b'x'}, None,
                 'the signed bundle holds base/extra.txt, which the unsigned one does not'),
                ('an entry dropped', {**dropped, **self.SIGNATURE}, None, 'base/dex/classes.dex is missing from the signed bundle'),
                ('a META-INF entry beyond the signature', {**self.UNSIGNED, **self.SIGNATURE, 'META-INF/OTHER.SF': b'x'}, None,
                 'the signed bundle holds META-INF/OTHER.SF beyond its signature'),
                ('no signature', dict(self.UNSIGNED), None, 'the signed bundle lacks META-INF/MANIFEST.MF'),
                ('a META-INF entry in the unsigned bundle', {**self.UNSIGNED, **self.SIGNATURE},
                 {**self.UNSIGNED, 'META-INF/MANIFEST.MF': b'm'}, 'the unsigned bundle holds META-INF/MANIFEST.MF')):
            with self.subTest(what=what):
                r = self._run(signed, unsigned)
                self.assertEqual((1, ''), (r.returncode, r.stdout))
                self.assertIn('aab-entries: refused: ' + text, r.stderr)


class TestBundletoolAndMountsLinter(unittest.TestCase):
    """linter: reads build.sh, build-release-apk.sh and Dockerfile.bundletool as text"""

    def test_r36_build_sh_mounts_only_the_clone_and_its_gradle_dir(self):
        """R36 (plan v4): the release build's docker run (the non-ELECBUILD_COMMIT path) mounts exactly the clone at
        /home/user/wspace/electrum and .buildozer/.gradle at /home/user/.gradle, both read-write, passes no -e; the
        "release" (signed) mode's ~/.keystore mount is not reached by build-release-apk.sh"""
        with open(BUILD_SH, encoding='utf-8') as f:
            src = f.read()
        run = src[src.index('\ndocker run --rm \\\n'):]
        run = run[:run.index('make_apk.sh "$@"')]
        self.assertEqual(['"$PROJECT_ROOT_OR_FRESHCLONE_ROOT":/home/user/wspace/electrum',
                          '"$PROJECT_ROOT_OR_FRESHCLONE_ROOT"/.buildozer/.gradle:/home/user/.gradle'],
                         re.findall(r'^\s+-v (\S+) \\$', run, re.M))
        self.assertNotIn(' -e ', run)
        self.assertNotIn('--mount', run)
        self.assertIn('DOCKER_RUN_FLAGS="$DOCKER_RUN_FLAGS -v $HOME/.keystore:/home/user/.keystore"', src)
        with open(RELEASE_SCRIPT, encoding='utf-8') as f:
            rel = f.read()
        self.assertIn('MODE=release-unsigned-aab;', rel)
        self.assertIn('MODE=release-unsigned;', rel)
        self.assertNotRegex(rel, r'build\.sh qml "\$ARCH" release\b')

    def test_r38_the_bundletool_pin_is_one_literal(self):
        with open(BUNDLETOOL_DOCKERFILE, encoding='utf-8') as f:
            df = f.read()
        with open(RELEASE_SCRIPT, encoding='utf-8') as f:
            rel = f.read()
        self.assertEqual([BUNDLETOOL_PIN, BUNDLETOOL_PIN], re.findall(r'\b[0-9a-f]{64}\b(?=  /opt/bundletool|")', df))
        self.assertEqual([BUNDLETOOL_PIN], re.findall(r'^BUNDLETOOL_SHA256=([0-9a-f]{64})$', rel, re.M))


class TestTestBuildFloor(unittest.TestCase):

    def _check(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            f = os.path.join(tmp, 'badging.txt')
            with open(f, 'w', encoding='utf-8') as fh:
                fh.write(text)
            return subprocess.run(['bash', TEST_SCRIPT, '--check-badging', f], capture_output=True, text=True,
                                  timeout=60)

    def test_v37_passes(self):
        r = self._check(V37_BADGING)
        self.assertEqual((0, 'versionCode 45408043 (floor 45408043)\n'), (r.returncode, r.stdout))

    def test_below_the_floor_refused(self):
        r = self._check(V37_BADGING.replace("versionCode='45408043'", "versionCode='45408042'"))
        self.assertEqual(1, r.returncode)
        self.assertIn('versionCode 45408042 below the floor 45408043 (v37)', r.stderr)

    def test_no_version_code_refused(self):
        r = self._check(V37_BADGING.replace(" versionCode='45408043'", ''))
        self.assertEqual(1, r.returncode)
        self.assertIn('no versionCode in the badging', r.stderr)


class TestTestBuildFloorCallLinter(unittest.TestCase):
    """linter: reads build-test-apk.sh as text; the floor that TestTestBuildFloor runs is applied to the badging of
    the APK the build made: one call, after the verification container, before the APK is stored"""

    def test_floor_applied_once_between_verification_and_store(self):
        with open(TEST_SCRIPT, encoding='utf-8') as f:
            src = f.read()
        call = '\ncheck_versioncode_floor "$VERIFY_OUT"\n'
        verify = '\nVERIFY_OUT=$(docker run '
        store = '\nstep "store APK '
        self.assertEqual((1, 1, 1), (src.count(call), src.count(verify), src.count(store)))
        self.assertLess(src.index(verify), src.index(call))
        self.assertLess(src.index(call), src.index(store))


class TestSpecAddJarsLinter(unittest.TestCase):
    """linter: buildozer_qml.spec read with ConfigParser(allow_no_value=True), as buildozer reads it; its env
    override APP_PACKAGE_NAME is a config.set before the value is read"""

    def test_jars_follow_the_dist_name(self):
        config = configparser.ConfigParser(allow_no_value=True)
        config.read(SPEC, encoding='utf-8')
        self.assertEqual('.buildozer/android/platform/*/build/libs_collections/Electrum/jar/*.jar',
                         config.get('app', 'android.add_jars'))
        config.set('app', 'package.name', 'wallet')
        self.assertEqual('.buildozer/android/platform/*/build/libs_collections/wallet/jar/*.jar',
                         config.get('app', 'android.add_jars'))
        self.assertEqual('org.electrum', config.get('app', 'package.domain'))


def _shell_function(src, name):
    start = src.index(f'\n{name}() {{\n') + 1
    end = src.index('\n}\n', start) + 3
    return src[start:end]


class TestMakeApkLinter(unittest.TestCase):
    """linter: reads make_apk.sh as text; the functions it cuts out run in bash with a stand-in for make"""

    def setUp(self):
        with open(MAKE_APK, encoding='utf-8') as f:
            self.src = f.read()

    def test_package_id_per_mode(self):
        self.assertEqual(1, self.src.count('\nexport APP_PACKAGE_DOMAIN=app.platurum.test\n'))
        block = self.src[self.src.index('RELEASE_MODE=""\n'):]
        block = block[:block.index('\nfi\n') + 4]
        self.assertIn('if [[ "$3" == "release" || "$3" == "release-unsigned" || "$3" == "release-unsigned-aab" ]] ; then\n',
                      block)
        self.assertIn('    export APP_PACKAGE_DOMAIN=app.platurum\n    export APP_PACKAGE_NAME=wallet\n', block)

    def test_every_abi_goes_through_build_abi(self):
        self.assertEqual(1, self.src.count('make $TARGET'))
        self.assertIn('make $TARGET', _shell_function(self.src, 'build_abi'))
        for call in ('    build_abi armeabi-v7a\n', '    build_abi arm64-v8a\n', '    build_abi x86_64\n',
                     '    build_abi "$2"\n'):
            self.assertEqual(1, self.src.count(call), call)
        calls = [line for line in self.src.splitlines()
                 if 'get_apk_versioncode.py' in line and not line.lstrip().startswith('#')]
        self.assertEqual(3, len(calls))  # the release scheme, the bundle's (--release null), the test scheme: all in build_abi
        for line in calls:
            self.assertIn(line + '\n', _shell_function(self.src, 'build_abi'))

    def test_stale_files_removed_before_make(self):
        fn = _shell_function(self.src, 'build_abi')
        self.assertLess(fn.index('rm -f "$built" "$named"'), fn.index('make $TARGET'))
        self.assertLess(fn.index('make $TARGET'), fn.index('[ -f "$built" ] || fail'))
        self.assertLess(fn.index('[ -f "$built" ] || fail'), fn.index('mv "$built" "$named"'))

    def _run(self, tmp, mode, *, make_creates, stale=()):
        """build_abi arm64-v8a in mode, with a make that records the versionCode and creates the wallet APK or not"""
        project = os.path.join(tmp, 'project')
        dist = os.path.join(project, 'dist')
        os.makedirs(dist, exist_ok=True)
        for name in stale:
            with open(os.path.join(dist, name), 'w') as f:
                f.write('stale')
        contrib_android = version_tree(os.path.join(tmp, 'tree'))
        functions = _shell_function(self.src, 'seed_release_dist') + _shell_function(self.src, 'build_abi')
        harness = f'''
set -e
fail() {{ echo "FAIL: $*" >&2; exit 1; }}
info() {{ echo "INFO: $*"; }}
make() {{
    echo "make $1 code=$APP_ANDROID_NUMERIC_VERSION archs=$APP_ANDROID_ARCHS" >> "{tmp}/make.log"
    if [ "{1 if make_creates else 0}" = 1 ]; then
        # buildozer names a bundle ...-release.aab (its aab mode is always "release"), an APK ...-<mode>.apk
        if [ "$RELEASE_MODE" = release-unsigned-aab ]; then echo fresh > "$PROJECT_ROOT/dist/wallet-1.2.3-arm64-v8a-release.aab"
        else echo fresh > "$PROJECT_ROOT/dist/wallet-1.2.3-arm64-v8a-$RELEASE_MODE.apk"; fi
    fi
}}
PROJECT_ROOT="{project}"
CONTRIB_ANDROID="{contrib_android}"
APP_PACKAGE_NAME=wallet
APK_VERSION=1.2.3
RELEASE_MODE="{mode}"
TARGET={'release' if mode else 'apk'}
{functions}
build_abi arm64-v8a
'''
        r = subprocess.run(['bash', '-c', harness], capture_output=True, text=True, timeout=60)
        make_log = ''
        if os.path.exists(os.path.join(tmp, 'make.log')):
            with open(os.path.join(tmp, 'make.log')) as f:
                make_log = f.read()
        return r, sorted(os.listdir(dist)), make_log, dist

    def test_release_build_renames_the_fresh_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            r, files, make_log, dist = self._run(tmp, 'release-unsigned', make_creates=True,
                                                 stale=['Platurum-1.2.3-arm64-v8a-release-unsigned.apk'])
            self.assertEqual(0, r.returncode, r.stderr)
            self.assertEqual(['Platurum-1.2.3-arm64-v8a-release-unsigned.apk'], files)
            with open(os.path.join(dist, files[0])) as f:
                self.assertEqual('fresh\n', f.read())
            self.assertEqual('make release code=102033 archs=arm64-v8a\n', make_log, r.stderr)

    def test_failed_release_build_never_passes_off_a_stale_file(self):  # edit E13
        with tempfile.TemporaryDirectory() as tmp:
            r, files, make_log, _ = self._run(
                tmp, 'release-unsigned', make_creates=False,
                stale=['wallet-1.2.3-arm64-v8a-release-unsigned.apk', 'Platurum-1.2.3-arm64-v8a-release-unsigned.apk'])
            self.assertEqual(1, r.returncode)
            self.assertIn('FAIL: the build made no', r.stderr)
            self.assertEqual([], files)
            self.assertEqual('make release code=102033 archs=arm64-v8a\n', make_log, r.stderr)

    def test_bundle_build_takes_the_null_digit_and_its_own_name(self):
        """BR-182: the bundle's code is the release scheme with digit 0 (1.2.3 → 102030, computed by hand); buildozer's
        wallet-1.2.3-arm64-v8a-release.aab becomes Platurum-1.2.3-arm64-v8a-release-unsigned.aab; stale files go first"""
        with tempfile.TemporaryDirectory() as tmp:
            r, files, make_log, dist = self._run(tmp, 'release-unsigned-aab', make_creates=True,
                                                 stale=['Platurum-1.2.3-arm64-v8a-release-unsigned.aab'])
            self.assertEqual(0, r.returncode, r.stderr)
            self.assertEqual(['Platurum-1.2.3-arm64-v8a-release-unsigned.aab'], files)
            with open(os.path.join(dist, files[0])) as f:
                self.assertEqual('fresh\n', f.read())
            self.assertEqual('make release code=102030 archs=arm64-v8a\n', make_log, r.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            r, files, make_log, _ = self._run(tmp, 'release-unsigned-aab', make_creates=False,
                                              stale=['wallet-1.2.3-arm64-v8a-release.aab'])
            self.assertEqual(1, r.returncode)
            self.assertIn('FAIL: the build made no', r.stderr)
            self.assertEqual([], files)

    def _store_permissions(self, spec_text):
        with tempfile.TemporaryDirectory() as tmp:
            spec = os.path.join(tmp, 'buildozer_qml.spec')
            with open(spec, 'w', encoding='utf-8') as f:
                f.write(spec_text)
            harness = _shell_function(self.src, 'store_permissions') + f'store_permissions "{spec}"\n'
            return subprocess.run(['bash', '-c', harness], capture_output=True, text=True, timeout=60)

    def test_store_permissions_drop_exactly_the_battery_permission(self):
        """the bundle's list (BR-27): the spec's without REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, order kept; refused when
        it is absent, twice, an entry is empty, or the spec lists the permissions as a section (literal spec texts)"""
        r = self._store_permissions('[app]\nandroid.permissions = INTERNET, REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, '
                                    'CAMERA, WAKE_LOCK\n')
        self.assertEqual((0, 'INTERNET, CAMERA, WAKE_LOCK\n'), (r.returncode, r.stdout), r.stderr)
        for text, why in (('[app]\nandroid.permissions = INTERNET, CAMERA\n', 'found 0'),
                          ('[app]\nandroid.permissions = REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, CAMERA, '
                           'REQUEST_IGNORE_BATTERY_OPTIMIZATIONS\n', 'found 2'),
                          ('[app]\nandroid.permissions = INTERNET, , REQUEST_IGNORE_BATTERY_OPTIMIZATIONS\n', 'found 1'),
                          ('[app]\nandroid.permissions = INTERNET, REQUEST_IGNORE_BATTERY_OPTIMIZATIONS\n'
                           '[app:android.permissions]\nINTERNET\n', 'as a section')):
            with self.subTest(why=why):
                r = self._store_permissions(text)
                self.assertEqual((1, ''), (r.returncode, r.stdout))
                self.assertIn(why, r.stderr)

    def test_store_permissions_of_the_shipped_spec(self):
        """the real spec: the 11 permissions of buildozer_qml.spec:119 at 1d26bdb2d without the battery one, typed by hand"""
        harness = _shell_function(self.src, 'store_permissions') + f'store_permissions "{SPEC}"\n'
        r = subprocess.run(['bash', '-c', harness], capture_output=True, text=True, timeout=60)
        self.assertEqual((0, 'INTERNET, CAMERA, WRITE_EXTERNAL_STORAGE, POST_NOTIFICATIONS, USE_BIOMETRIC, '
                             'ACCESS_NETWORK_STATE, RECEIVE_BOOT_COMPLETED, FOREGROUND_SERVICE, '
                             'FOREGROUND_SERVICE_DATA_SYNC, WAKE_LOCK\n'), (r.returncode, r.stdout), r.stderr)

    def test_debug_build_keeps_the_test_scheme_and_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            r, files, make_log, _ = self._run(tmp, '', make_creates=False,
                                              stale=['Electrum-0.1.0-arm64-v8a-debug.apk'])
            self.assertEqual(0, r.returncode, r.stderr)
            self.assertEqual(['Electrum-0.1.0-arm64-v8a-debug.apk'], files)
            self.assertEqual('make apk code=45408043 archs=arm64-v8a\n', make_log, r.stderr)

    def test_release_dist_seeded_once_from_the_electrum_dist(self):
        with tempfile.TemporaryDirectory() as tmp:
            build = os.path.join(tmp, 'project', '.buildozer', 'android', 'platform', 'build-arm64-v8a', 'build')
            for d in ('aidl', 'javaclasses', 'libs_collections', 'python-installs'):
                os.makedirs(os.path.join(build, d, 'Electrum', 'x'))
            os.makedirs(os.path.join(build, 'python-installs', 'wallet.partial', 'half'))  # an interrupted copy
            os.makedirs(os.path.join(build, 'javaclasses', 'wallet', 'own'))  # already seeded: left alone
            r, _, _, _ = self._run(tmp, 'release-unsigned', make_creates=True)
            self.assertEqual(0, r.returncode, r.stderr)
            self.assertEqual(['Electrum', 'wallet'], sorted(os.listdir(os.path.join(build, 'aidl'))))
            self.assertEqual(['x'], os.listdir(os.path.join(build, 'libs_collections', 'wallet')))
            self.assertEqual(['x'], os.listdir(os.path.join(build, 'python-installs', 'wallet')))
            self.assertEqual(['Electrum', 'wallet'], sorted(os.listdir(os.path.join(build, 'python-installs'))))
            self.assertEqual(['own'], os.listdir(os.path.join(build, 'javaclasses', 'wallet')))
            self.assertEqual(['x'], os.listdir(os.path.join(build, 'libs_collections', 'Electrum')))
            self.assertFalse(os.path.exists(os.path.join(build, 'aars')))

    def _run_identity_to_dispatch(self, tmp, *args):
        """make_apk.sh from its test package id through the per-ABI dispatch, run as `make_apk.sh qml *args` in a
        tree of version_tree. The stand-in for make on PATH (a program: it sees only exported variables) plays
        buildozer: the package id is package.domain + '.' + package.name in lower case (_get_package), an
        environment variable APP_PACKAGE_DOMAIN or APP_PACKAGE_NAME overrides the spec's value, the release mode is
        "release" only with all four P4A_RELEASE_* set (get_release_mode), and the file is
        dist/<package.name>-<version>-<archs>-<mode>.apk (bin_dir of the spec)"""
        config = configparser.ConfigParser(allow_no_value=True)
        config.read(SPEC, encoding='utf-8')
        spec_name, spec_domain = config.get('app', 'package.name'), config.get('app', 'package.domain')
        project = os.path.join(tmp, 'project')
        contrib_android = version_tree(project)
        dist = os.path.join(project, 'dist')
        os.makedirs(dist)
        open(os.path.join(contrib_android, 'android_debug.keystore'), 'w').close()  # no keytool
        bindir = os.path.join(tmp, 'bin')
        os.makedirs(bindir)
        with open(os.path.join(bindir, 'make'), 'w', encoding='utf-8') as f:
            f.write(f'''#!/bin/bash
name="${{APP_PACKAGE_NAME:-{spec_name}}}"
domain="${{APP_PACKAGE_DOMAIN:-{spec_domain}}}"
if [ "$1" = apk ]; then mode=debug
elif [ -n "${{P4A_RELEASE_KEYALIAS+x}}" ] && [ -n "${{P4A_RELEASE_KEYSTORE_PASSWD+x}}" ] \\
        && [ -n "${{P4A_RELEASE_KEYSTORE+x}}" ] && [ -n "${{P4A_RELEASE_KEYALIAS_PASSWD+x}}" ]; then mode=release
else mode=release-unsigned
fi
echo "make $1 id=$(echo "$domain.$name" | tr A-Z a-z) code=$APP_ANDROID_NUMERIC_VERSION archs=$APP_ANDROID_ARCHS" >> "{tmp}/make.log"
if [ "${{APP_ANDROID_RELEASE_ARTIFACT:-}}" = aab ]; then
    # a bundle: buildozer's aab mode is always "release"; the permissions of its env override
    echo "  artifact=aab permissions=$APP_ANDROID_PERMISSIONS" >> "{tmp}/make.log"
    echo fresh > "{dist}/$name-1.2.3-$APP_ANDROID_ARCHS-release.aab"
else
    echo fresh > "{dist}/$name-1.2.3-$APP_ANDROID_ARCHS-$mode.apk"
fi
''')
        os.chmod(os.path.join(bindir, 'make'), 0o755)
        start = self.src.index('\nexport APP_PACKAGE_DOMAIN=app.platurum.test\n') + 1
        segment = self.src[start:self.src.index('\npopd\n', start) + 1]
        shutil.copy(SPEC, os.path.join(contrib_android, 'buildozer_qml.spec'))  # store_permissions reads it
        harness = f'''set -e
fail() {{ echo "FAIL: $*" >&2; exit 1; }}
info() {{ echo "INFO: $*"; }}
PROJECT_ROOT="{project}"
CONTRIB_ANDROID="{contrib_android}"
ELEC_APK_GUI=qml
cd "$CONTRIB_ANDROID"
{segment}'''
        r = subprocess.run(['bash', '-c', harness, 'make_apk.sh', 'qml', *args], capture_output=True, text=True,
                           timeout=60, env={'PATH': bindir + os.pathsep + os.environ['PATH'], 'HOME': tmp})
        make_log = ''
        if os.path.exists(os.path.join(tmp, 'make.log')):
            with open(os.path.join(tmp, 'make.log')) as f:
                make_log = f.read()
        return r, make_log, sorted(os.listdir(dist))

    def test_mode_block_and_build_abi_per_mode(self):
        for args, make_log, files in (
                (('arm64-v8a', 'debug'),
                 f'make apk id={TEST_ID} code=45408043 archs=arm64-v8a\n',
                 ['Electrum-1.2.3-arm64-v8a-debug.apk']),
                (('arm64-v8a', 'release-unsigned'),
                 f'make release id={RELEASE_ID} code=102033 archs=arm64-v8a\n',
                 ['Platurum-1.2.3-arm64-v8a-release-unsigned.apk']),
                (('arm64-v8a', 'release', 'pw'),
                 f'make release id={RELEASE_ID} code=102033 archs=arm64-v8a\n',
                 ['Platurum-1.2.3-arm64-v8a-release.apk']),
                (('all', 'release-unsigned'),
                 f'make release id={RELEASE_ID} code=102032 archs=armeabi-v7a\n'
                 f'make release id={RELEASE_ID} code=102033 archs=arm64-v8a\n'
                 f'make release id={RELEASE_ID} code=102034 archs=x86_64\n',
                 ['Platurum-1.2.3-arm64-v8a-release-unsigned.apk', 'Platurum-1.2.3-armeabi-v7a-release-unsigned.apk',
                  'Platurum-1.2.3-x86_64-release-unsigned.apk']),
                # BR-182: the bundle — the release id, code 102030 (digit 0), buildozer's aab override, the spec's
                # permissions (buildozer_qml.spec:119 at 1d26bdb2d) without the battery one, typed by hand
                (('arm64-v8a', 'release-unsigned-aab'),
                 f'make release id={RELEASE_ID} code=102030 archs=arm64-v8a\n'
                 '  artifact=aab permissions=INTERNET, CAMERA, WRITE_EXTERNAL_STORAGE, POST_NOTIFICATIONS, USE_BIOMETRIC, '
                 'ACCESS_NETWORK_STATE, RECEIVE_BOOT_COMPLETED, FOREGROUND_SERVICE, FOREGROUND_SERVICE_DATA_SYNC, '
                 'WAKE_LOCK\n',
                 ['Platurum-1.2.3-arm64-v8a-release-unsigned.aab'])):
            with self.subTest(args=args), tempfile.TemporaryDirectory() as tmp:
                r, got_log, got_files = self._run_identity_to_dispatch(tmp, *args)
                self.assertEqual((0, make_log, files), (r.returncode, got_log, got_files), r.stderr)


if __name__ == '__main__':
    unittest.main()
