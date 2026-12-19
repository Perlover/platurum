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
Fix round 1 of track aab-build (reviews A and B of 8d98474e8, .brand/notes/tracks/aab-build/fix-1.md):
- TestReleaseClonePreparation P4g: an existing <area>/src that is not a release clone (no marker naming it) is refused
  before anything is removed; P7b: a seeded .gradle link; TestReleaseAabBuildPath: the real builder's --aab build
  path and its record; TestBuildShReleaseMounts: the real build.sh with a stand-in docker, per build mode;
  escape sequences on the verification containers' stderr and in aab-entries.py's refusals.
Track build-guards (BR-390 = audit A-02, BR-393 = A-05; plan v1 and the edits E1–E9 of its check, .track/ of that track):
- TestReleaseQtJarsOfThisAbi: the real build-release-apk.sh (_ClonePrep, whose stand-in build now writes a wallet dist
  whose packed jars equal this ABI's collection): a log naming another ABI's libs_collections, a packed jar of other
  bytes, links, odd names and special files among the container's files are refused; a stale unlisted jar is not read.
- TestReleaseAabVerifyOnly: the bundle's <application> must say allowBackup="false" and name the data extraction rules.

Linters (they read product sources as text):
- TestSpecAddJarsLinter: android.add_jars of buildozer_qml.spec, read with ConfigParser as buildozer reads it.
- TestMakeApkLinter: the package id per build mode in make_apk.sh, and its functions seed_release_dist and
  build_abi cut out of the text and run in bash with a stand-in for make (edits E11, E13); and the script from its
  test package id through the per-ABI dispatch (the mode block, build_abi, the build types) cut out and run per
  mode, with a stand-in for make that plays buildozer.
- TestTestBuildFloorCallLinter: the versionCode floor is applied once in the real build path of build-test-apk.sh.
- TestMakeApkLinter (track build-guards): the Qt jar mask each build_abi call exports, per mode and ABI; TestSpecAddJarsLinter:
  that mask is the spec's with platform/*/ narrowed to build-<ABI>, and buildozer's interpolation gives the dist's path.
"""
import configparser
import fcntl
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
import warnings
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


# BR-640 (plan v3 D6): the versions plan v3 D1 sets, typed here: the build scripts judge an artefact's `### toolchain`
# lines against the python3 and openssl recipes of the tree
TOOLCHAIN_RECIPES = {'python3': '3.14.10', 'openssl': '3.5.9'}


def toolchain_recipes(tree):
    """the two recipe files of `tree` the build scripts read their expected Python and OpenSSL from (only the line
    they read)"""
    for name, version in TOOLCHAIN_RECIPES.items():
        d = os.path.join(tree, 'contrib', 'android', 'p4a_recipes', name)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, '__init__.py'), 'w', encoding='utf-8') as f:
            f.write(f'class Recipe:\n    version = "{version}"\n')


def version_tree(tmp, *, electrum_version='4.8.4', platurum_version='1.2.3'):
    """a tree with the real get_apk_versioncode.py and its own electrum/version.py (and, BR-640, the two recipe
    files of toolchain_recipes)"""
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
    toolchain_recipes(tmp)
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
gms_dex 1
gms_identity_dex 1
androidx_dex 1
glue_dex 1
### packaged QML (assets/private.tar)
classic_qml 0
classic_plugin_qml 0
m3_qml 151
fork_catalogs {catalogs}
fork_catalog_ru 1
play_python 5
play_init 1
### harness (BR-458)
testkit 0
testkit_marker 0
fault_markers 0
scan_control 10
### pyjnius (BR-426)
bound_methods 0
### toolchain (BR-640)
cpython 3.14.10
openssl 3.5.9
kotlin_referenced 899
kotlin_missing 0
"""
# (BR-640, track android-490, plan v3 D6: the toolchain section added by hand, its values those of plan v3 D1 — the
# trees of these cells carry the python3 and openssl recipes with them, toolchain_recipes below; review B I4: its
# kotlin_referenced line typed from the record of the track's real release APK, 19.12.2026 — 899
# (release/out/2026-12-19-130333-07a48bbb7/Platurum-1.4.1-arm64-v8a-release-unsigned.txt; the bundle's universal APK of
# 2026-12-19-130708-07a48bbb7 printed the same 899))
# (BR-458, track emu-harness, plan v1 P10 + check E9/E10/E17: the harness section as the scripts print it for a build
# without the probe, added by hand; scan_control = the lines carrying ELECTRUM_VERSION (review round 1 R5): 10, measured
# 06.12.2026 on the test APK …-210824-arm64-v8a-ec9dd25fb)
# (BR-426, track crash-v56-426: the pyjnius section as the scripts' extraction counts it in H1's jnius.so — 0, measured
# on the recorded APK 05.12.2026; H1 predates the bound-methods patch)
# (BR-260, track cloud-play: the variant's six lines as the release play build of 1022ef8dd + the track printed them,
# .apk-build/evidence/cloud-play/builds/B4.out; the default variant is play)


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

# the bundle's <application> line; track build-guards (BR-393, check E9): only the attribute android:dataExtractionRules
# inserted, at its place in the line bundletool printed for the bundle of H1 (attributes in name order:
# out/2026-12-03-204959-68cfa1ae3-wd/Platurum-1.0.2-arm64-v8a-release-unsigned-aab.txt)
AAB_APPLICATION = ('manifest: <application android:allowBackup="false" '
                   'android:dataExtractionRules="@xml/platurum_data_extraction_rules" android:extractNativeLibs="true" '
                   'android:icon="@mipmap/icon" android:label="@string/app_name">')
AAB_APPLICATION_WITHOUT_RULES = ('manifest: <application android:allowBackup="false" android:extractNativeLibs="true" '
                                 'android:icon="@mipmap/icon" android:label="@string/app_name">')
AAB_APPLICATION_ALLOWS_BACKUP = ('manifest: <application android:allowBackup="true" '
                                 'android:dataExtractionRules="@xml/platurum_data_extraction_rules" '
                                 'android:extractNativeLibs="true" android:icon="@mipmap/icon" android:label="@string/app_name">')


def aab_verify_out(*, manifest_perms=AAB_PERMISSIONS, aapt_perms=AAB_PERMISSIONS, code='102030', abis='arm64-v8a ',
                   jar=(BUNDLETOOL_PIN,), sig_entries='0', validate='0', label='Platurum', sdk23=(), catalogs=3,
                   target='36', application=None):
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
              f'manifest: <uses-sdk android:minSdkVersion="26" android:targetSdkVersion="{target}"/>']
    lines += [f'manifest: <uses-permission android:name="android.permission.{p}"/>' for p in manifest_perms]
    lines += [f'manifest: <uses-permission-sdk-23 android:name="android.permission.{p}"/>' for p in sdk23]
    lines += [application or AAB_APPLICATION,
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

    def _run(self, tmp, verify_out, kind=('--aab',)):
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
        return subprocess.run(['bash', script, 'arm64-v8a', *kind, '--verify-only', os.path.join(tmp, 'aab', 'Platurum.aab')],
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
            ('catalogs', dict(catalogs=2), 'fork catalogs in the AAB: 2, language files: 3'),
            # fix round 1 (review B finding 3): acceptance 1's target API, read from the bundle's manifest only
            ('targetSdk 35', dict(target='35'), "the bundle's targetSdkVersion is not 36"),
            # track build-guards (BR-393, plan v1 D4, check E9): the data stays on the phone
            ('no data extraction rules', dict(application=AAB_APPLICATION_WITHOUT_RULES),
             'the bundle\'s <application> has no android:dataExtractionRules="@xml/platurum_data_extraction_rules"'),
            ('backup allowed', dict(application=AAB_APPLICATION_ALLOWS_BACKUP),
             'the bundle\'s <application> does not say android:allowBackup="false"'))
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

    def test_no_escape_sequence_from_the_verification_container_s_stderr(self):
        """fix round 1 (review A finding 3): a verification container's stderr — aapt, unzip, java reading a file the
        networked build container wrote — reaches the terminal as printable ASCII, for the bundle and for the APK"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            self._run(tmp, aab_verify_out())   # makes the tree and the stand-ins
            with open(os.path.join(tmp, 'bin', 'docker'), 'w', encoding='utf-8') as f:
                f.write('#!/bin/bash\n'
                        'case "$1" in\n'
                        '    image) case "$*" in\n'
                        '        *platurum.bundletool.sha256*) echo ' + BUNDLETOOL_PIN + ' ;;\n'
                        '        *platurum.bundletool.base*|*{{.Id}}*) echo sha256:' + 'ab' * 32 + ' ;;\n'
                        '        esac; exit 0 ;;\n'
                        f'    run) cat "{tmp}/verify.out"\n'
                        "         printf 'aapt: \\033]52;c;eA==\\007 W \\033[31mred\\n' >&2 ;;\n"
                        '    *) echo "stand-in docker: unexpected $1" >&2; exit 2 ;;\n'
                        'esac\n')
            for what, kind, out in (('bundle', ('--aab',), aab_verify_out()),
                                    ('APK', (), RELEASE_VERIFY_OUT.format(catalogs=3))):
                with self.subTest(what=what):
                    r = self._run(tmp, out, kind)
                    self.assertEqual((0, 0), (r.stderr.count('\x1b'), r.stderr.count('\x07')), ascii(r.stderr))
                    self.assertIn('aapt: ]52;c;eA== W [31mred\n', r.stderr)
                    self.assertEqual(0, r.returncode, r.stderr)


# track build-guards (check E2): what p4a leaves in the release clone's cache for build_abi arm64-v8a — the dist's
# build.gradle naming the jars it packs (p4a's template: implementation files('src/main/libs/<name>')), the copies in
# src/main/libs, and this ABI's collection with the same bytes. Written before a cell's extra, so that an extra can
# change it and an extra ending in `exit 0` still has it.
STANDIN_PLATFORM = '.buildozer_qml/android/platform/build-arm64-v8a'
STANDIN_DIST = (
    f'P={STANDIN_PLATFORM}\n'
    'mkdir -p "$P/dists/wallet/src/main/libs" "$P/build/libs_collections/wallet/jar"\n'
    'printf \'%s\\n\' "dependencies {" "    implementation files(\'src/main/libs/Qt6Android.jar\')" '
    '"    implementation files(\'src/main/libs/Qt6AndroidQuick.jar\')" "}" > "$P/dists/wallet/build.gradle"\n'
    'for j in Qt6Android Qt6AndroidQuick; do echo "arm64 $j" > "$P/build/libs_collections/wallet/jar/$j.jar"; '
    'cp "$P/build/libs_collections/wallet/jar/$j.jar" "$P/dists/wallet/src/main/libs/$j.jar"; done\n')
# BR-640 (review of track android-490, PB-1): the p4a command lines a release build's log holds, recorded from a real
# release APK build (tests/fixtures_android/README.md): build-release-apk.sh refuses a log whose p4a commands lack the
# spec's p4a.extra_args
STANDIN_P4A_LINES = os.path.join(ROOT, 'tests', 'fixtures_android', 'p4a_run_lines', 'release-arm64-v8a.log')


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

    @property
    def marker(self):
        return self.clone + '.release-clone'

    def mark(self):
        """the marker a run of build-release-apk.sh leaves next to the clone it made (fix round 1): the clone's resolved
        path and a newline — a cell planting a previous clone plants it too"""
        with open(self.marker, 'w', encoding='utf-8') as f:
            f.write(self.clone + '\n')

    def write_build_sh(self, extra):
        """the stand-in build.sh: the p4a command lines buildozer logs (BR-640, review PB-1: those of a real release
        build, STANDIN_P4A_LINES, or the file $STANDIN_P4A_LOG names), the wallet dist of this ABI as p4a leaves it
        (STANDIN_DIST: build.gradle packing two jars, equal to those of the collection), $extra (shell, run in the
        clone), then a fresh APK in dist/ and the Qt jar line"""
        p = os.path.join(self.repo, 'contrib', 'android', 'build.sh')
        with open(p, 'w', encoding='utf-8') as f:
            f.write('#!/bin/bash\nset -e\ncd "$(dirname "$0")/../.."\n'
                    f'cat "${{STANDIN_P4A_LOG:-{STANDIN_P4A_LINES}}}"\n' + STANDIN_DIST + extra +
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

    def _argv_env(self, args, env):
        # the output directory is named to the second (build-release-apk.sh STAMP, taken after the run started): a run
        # starts only in a second after the one the previous run ENDED in, so two runs never share one
        while int(time.time()) <= getattr(self, '_last', 0):
            time.sleep(0.05)
        self._last = int(time.time())
        e = {'PATH': self.bin + os.pathsep + os.environ['PATH'], 'HOME': os.path.join(self.t, 'home'),
             'PLATURUM_RELEASE_BUILD_DIR': self.area, 'PLATURUM_BUILD_DIR': os.path.join(self.t, 'testarea'),
             'PLATURUM_LOCK': os.path.join(self.t, 'lock'), 'GIT_CONFIG_GLOBAL': self.gitcfg, 'GIT_CONFIG_NOSYSTEM': '1',
             'TMPDIR': self.t}
        e.update(dict(env))
        return ['bash', os.path.join(self.repo, 'contrib', 'platurum', 'build-release-apk.sh'), 'arm64-v8a', *args], e

    def run(self, *args, env=()):
        argv, e = self._argv_env(args, env)
        try:
            return subprocess.run(argv, capture_output=True, text=True, timeout=120, env=e)
        finally:
            self._last = int(time.time())

    def start(self, *args, env=()):
        """the run in the background (stdout and stderr pipes): for a cell that acts while it waits for the lock"""
        argv, e = self._argv_env(args, env)
        return subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True,
                                env=e)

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
        a stray object, a submodule git dir with its own hook and fsmonitor, a hard link with a planted .unshare link;
        the clone is a previous release clone: its marker is there"""
        os.makedirs(c.clone)
        c.mark()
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
        """P4b: a release clone (its marker there) whose .git is gone — a run killed between the removal and the move;
        P4c: its .git a link to a directory outside"""
        with tempfile.TemporaryDirectory() as tmp:
            c = self._prep(tmp)
            os.makedirs(os.path.join(c.clone, '.buildozer_qml', 'kept'))
            c.mark()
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
            c.mark()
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
            c.mark()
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
            c.mark()
            os.symlink(os.path.join(c.repo, '.git'), os.path.join(c.clone, '.git'))
            before = _listing(os.path.join(c.repo, '.git'))
            r = c.run()
            self.assertEqual(1, r.returncode)
            self.assertIn(f"{c.clone}/.git is the git directory {c.repo}/.git of this repository; nothing is removed",
                          r.stderr)
            self.assertEqual(before, _listing(os.path.join(c.repo, '.git')))
            self.assertTrue(os.path.islink(os.path.join(c.clone, '.git')))

    @staticmethod
    def _tree(top):
        """every path under top, its .git included: (kind, bytes or link target) — byte-unchanged means equal"""
        out = {}
        for dirpath, dirnames, filenames in os.walk(top):
            for n in dirnames + filenames:
                p = os.path.join(dirpath, n)
                if os.path.islink(p):
                    out[os.path.relpath(p, top)] = ('link', os.readlink(p))
                elif os.path.isdir(p):
                    out[os.path.relpath(p, top)] = ('dir',)
                else:
                    with open(p, 'rb') as f:
                        out[os.path.relpath(p, top)] = ('file', f.read())
        return out

    @staticmethod
    def _read(path):
        if not os.path.lexists(path):
            return None
        with open(path, encoding='utf-8') as f:
            return f.read()

    def test_p4g_an_existing_src_that_is_no_release_clone_is_refused_untouched(self):
        """fix round 1 (reviews A and B, finding 1): a wrong PLATURUM_RELEASE_BUILD_DIR whose src/ is another repository
        with history, a plain data directory, or one whose marker names another path — and a src.git-new next to a src
        not made yet — is refused before anything is created or removed: src byte-unchanged, no src.git-new made or
        removed, no out/, the stand-in build.sh not run. Fix round 2 (review A2): an unlistable or unsearchable
        repository (N1) is no empty directory; the marking command is offered only for a src that looks like a release
        clone, .buildozer_qml/ and contrib/android/build.sh (N2) — a foreign directory gets none"""
        foreign = ("build-release-apk: FAILED at step 'check build area': {c} exists and is not a release clone made by "
                   "this script (no marker {c}.release-clone naming it): nothing is removed. It does not look like a "
                   "release clone either (no .buildozer_qml/ and contrib/android/build.sh): check "
                   "PLATURUM_RELEASE_BUILD_DIR\n")
        clone_like = ("build-release-apk: FAILED at step 'check build area': {c} exists and is not a release clone made "
                      "by this script (no marker {c}.release-clone naming it): nothing is removed. Check "
                      "PLATURUM_RELEASE_BUILD_DIR; it looks like a release clone (.buildozer_qml/ and "
                      "contrib/android/build.sh): if it is one made before the marker existed, mark it once with: "
                      "printf '%s\\n' {c} > {c}.release-clone\n")
        git_new = ("build-release-apk: FAILED at step 'check build area': {c}.git-new exists next to a clone this script "
                   "has not made: nothing is removed\n")

        def another_repository(c):
            os.makedirs(os.path.join(c.clone, 'project'))
            c.git('init', '-q', cwd=c.clone)
            for i in (1, 2):
                with open(os.path.join(c.clone, 'history.txt'), 'a') as f:
                    f.write(f'commit {i}\n')
                c.git('add', '-A', cwd=c.clone)
                c.git('commit', '-q', '-m', f'own {i}', cwd=c.clone)
            with open(os.path.join(c.clone, 'project', 'untracked.txt'), 'w') as f:
                f.write('work\n')

        def data_directory(c):
            os.makedirs(os.path.join(c.clone, 'notes'))
            with open(os.path.join(c.clone, 'notes', 'precious.txt'), 'w') as f:
                f.write('precious\n')
            os.symlink('notes/precious.txt', os.path.join(c.clone, 'link'))

        def marker_of_another_path(c):
            data_directory(c)
            with open(c.marker, 'w') as f:
                f.write(os.path.join(c.t, 'elsewhere', 'src') + '\n')

        def foreign_git_new(c):
            os.makedirs(os.path.join(c.area, 'src.git-new'))
            with open(os.path.join(c.area, 'src.git-new', 'keep'), 'w') as f:
                f.write('keep\n')

        def old_release_clone(c):
            """a release clone of a build before the marker: its cache and the build script (and a stale file)"""
            os.makedirs(os.path.join(c.clone, '.buildozer_qml', 'kept'))
            os.makedirs(os.path.join(c.clone, 'contrib', 'android'))
            with open(os.path.join(c.clone, 'contrib', 'android', 'build.sh'), 'w') as f:
                f.write('#!/bin/bash\n')
            with open(os.path.join(c.clone, 'stale.txt'), 'w') as f:
                f.write('stale\n')

        def moved_release_clone(c):
            old_release_clone(c)
            with open(c.marker, 'w') as f:
                f.write(os.path.join(c.t, 'elsewhere', 'src') + '\n')

        for what, plant, message, mode in (
                ('another repository with history', another_repository, foreign, None),
                ('a plain data directory', data_directory, foreign, None),
                ('a marker naming another path', marker_of_another_path, foreign, None),
                ('a src.git-new next to no src', foreign_git_new, git_new, None),
                ('another repository, unlistable (mode 0300)', another_repository, foreign, 0o300),
                ('another repository, unsearchable (mode 0600)', another_repository, foreign, 0o600),
                ('a release clone made before the marker', old_release_clone, clone_like, None),
                ('a release clone moved here (its marker naming another path)', moved_release_clone, clone_like, None)):
            with self.subTest(what=what), tempfile.TemporaryDirectory() as tmp:
                c = self._prep(tmp)
                c.write_build_sh(f'echo ran >> "{c.canary}"')
                c.git('commit', '-q', '-am', 'c2', cwd=c.repo)
                plant(c)
                before = self._tree(c.area)
                if mode is not None:
                    os.chmod(c.clone, mode)
                try:
                    r = c.run()
                finally:
                    if mode is not None:
                        os.chmod(c.clone, 0o755)   # listable again: compared below, removed with the temporary tree
                self.assertEqual(1, r.returncode, r.stderr)
                self.assertTrue(r.stderr.endswith(message.format(c=c.clone)), r.stderr)
                self.assertEqual(before, self._tree(c.area))
                self.assertEqual([], c.canary_lines())

    def test_p4g_the_offered_command_marks_a_release_clone(self):
        """fix round 2 (review A2 N2): the command the refusal offers for a release clone made before the marker, run
        as printed, marks it — and the next run prepares that clone (its cache kept, the commit checked out)"""
        with tempfile.TemporaryDirectory() as tmp:
            c = self._prep(tmp)
            os.makedirs(os.path.join(c.clone, '.buildozer_qml', 'kept'))
            os.makedirs(os.path.join(c.clone, 'contrib', 'android'))
            with open(os.path.join(c.clone, 'contrib', 'android', 'build.sh'), 'w') as f:
                f.write('#!/bin/bash\n')
            r = c.run()
            self.assertEqual(1, r.returncode, r.stderr)
            lead = 'mark it once with: '
            self.assertEqual(1, r.stderr.count(lead), r.stderr)
            command = r.stderr[r.stderr.index(lead) + len(lead):].rstrip('\n')
            subprocess.run(['bash', '-c', command], check=True, timeout=60)
            self.assertEqual(c.clone + '\n', self._read(c.marker))
            r = c.run()
            self.assertEqual(0, r.returncode, r.stderr)
            self.assertTrue(os.path.isdir(os.path.join(c.clone, '.buildozer_qml', 'kept')))
            self.assertEqual(c.commit, c.git('rev-parse', 'HEAD', cwd=c.clone).strip())

    def test_p4g_the_marker_is_written_with_the_clone(self):
        """fix round 1: the run that makes src/ (absent, or an empty directory) writes the marker next to it — the
        clone's path and a newline — and the next run prepares that clone"""
        for what, plant in (('no src', lambda c: None), ('an empty src', lambda c: os.makedirs(c.clone))):
            with self.subTest(what=what), tempfile.TemporaryDirectory() as tmp:
                c = self._prep(tmp)
                plant(c)
                r = c.run()
                self.assertEqual(0, r.returncode, r.stderr)
                self.assertEqual(c.clone + '\n', self._read(c.marker))
                r = c.run()
                self.assertEqual(0, r.returncode, r.stderr)
                self.assertEqual(c.commit, c.git('rev-parse', 'HEAD', cwd=c.clone).strip())

    def test_p4h_the_clone_is_checked_again_under_the_lock(self):
        """fix round 1: src/ absent when the run starts, a data directory planted there while the run waits for the
        build lock (held here) → refused at 'prepare clone', under the lock, before anything is removed: src
        byte-unchanged, no marker, the stand-in build.sh not run"""
        with tempfile.TemporaryDirectory() as tmp:
            c = self._prep(tmp)
            c.write_build_sh(f'echo ran >> "{c.canary}"')
            c.git('commit', '-q', '-am', 'c2', cwd=c.repo)
            with open(os.path.join(c.t, 'lock'), 'a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                p = c.start()
                seen = []
                for line in p.stdout:
                    seen.append(line)
                    if 'busy, waiting' in line:
                        break
                self.assertIn('busy, waiting', seen[-1] if seen else '', seen)
                os.makedirs(os.path.join(c.clone, 'notes'))
                with open(os.path.join(c.clone, 'notes', 'precious.txt'), 'w') as f:
                    f.write('precious\n')
                before = self._tree(c.clone)
            out, err = p.communicate(timeout=120)   # the lock is free once the file is closed
            self.assertEqual(1, p.returncode, err)
            self.assertTrue(err.endswith(f"build-release-apk: FAILED at step 'prepare clone {c.clone}': {c.clone} exists "
                                         'and is not a release clone made by this script (no marker '
                                         f'{c.clone}.release-clone naming it): nothing is removed. It does not look like '
                                         'a release clone either (no .buildozer_qml/ and contrib/android/build.sh): '
                                         'check PLATURUM_RELEASE_BUILD_DIR\n'), err)
            self.assertEqual(before, self._tree(c.clone))
            self.assertEqual((False, []), (os.path.lexists(c.marker), c.canary_lines()))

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
                c.mark()
                if link == '.buildozer_qml':
                    os.rmdir(os.path.join(c.clone, '.buildozer_qml'))
                os.symlink(keys, os.path.join(c.clone, link))
                c.write_build_sh(f'echo ran >> "{c.canary}"')
                c.git('commit', '-q', '-am', 'c2', cwd=c.repo)
                r = c.run()
                self.assertEqual(1, r.returncode)
                self.assertIn(f"{c.clone}/{link} is a symbolic link: remove it by hand", r.stderr)
                self.assertEqual([], c.canary_lines())

    def test_p7b_a_seeded_gradle_link(self):
        """fix round 1 (review B finding 2, its probe ProbeSeedWithGradleLink): --seed-cache DIR whose .gradle is a link
        to a directory outside — copied as a link into .buildozer_qml/.gradle, which build.sh would hand to docker as a
        mount source — is refused after the seeding, before build.sh runs"""
        with tempfile.TemporaryDirectory() as tmp:
            c = self._prep(tmp)
            keys = os.path.join(c.t, 'keys')
            os.makedirs(keys)
            seed = os.path.join(c.t, 'seed')
            os.makedirs(os.path.join(seed, 'android'))
            os.symlink(keys, os.path.join(seed, '.gradle'))
            c.write_build_sh(f'echo ran >> "{c.canary}"')
            c.git('commit', '-q', '-am', 'c2', cwd=c.repo)
            r = c.run('--seed-cache', seed)
            self.assertEqual(1, r.returncode, r.stderr)
            self.assertIn(f"{c.clone}/.buildozer_qml/.gradle is a symbolic link: remove it by hand", r.stderr)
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


class TestReleaseAabBuildPath(unittest.TestCase):
    """fix round 1 (review B finding 4, its probe ProbeAabBuildPath): the real build-release-apk.sh --aab BUILD path
    (_ClonePrep, a stand-in build.sh writing a bundle, a stand-in docker answering the bundletool image's labels and
    printing the recorded bundle verification) — build.sh's build type, the stored bundle and its record's name and
    lines, which release-tag.sh's check_record reads"""

    def test_the_bundle_and_its_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = _ClonePrep(os.path.realpath(tmp))
            shutil.copy(SPEC, os.path.join(c.repo, 'contrib', 'android', 'buildozer_qml.spec'))
            c.write_build_sh(f'echo "$@" >> "{c.t}/build-sh.argv"; mkdir -p dist; '
                             'echo bundle > dist/Platurum-1.2.3-arm64-v8a-release-unsigned.aab')
            c.git('add', '-A', cwd=c.repo)
            c.git('commit', '-q', '-m', 'c2', cwd=c.repo)
            commit = c.git('rev-parse', 'HEAD', cwd=c.repo).strip()
            with open(os.path.join(c.t, 'verify.out'), 'w', encoding='utf-8') as f:
                f.write(aab_verify_out(catalogs=1))
            with open(os.path.join(c.bin, 'docker'), 'w', encoding='utf-8') as f:
                f.write('#!/bin/bash\n'
                        'case "$1" in\n'
                        f'    ps) cat "{c.t}/containers" ;;\n'
                        '    image) case "$*" in\n'
                        '        *platurum.bundletool.sha256*) echo ' + BUNDLETOOL_PIN + ' ;;\n'
                        '        *platurum.bundletool.base*|*{{.Id}}*) echo sha256:' + 'ab' * 32 + ' ;;\n'
                        '        esac; exit 0 ;;\n'
                        f'    run) cat "{c.t}/verify.out" ;;\n'
                        '    *) echo "stand-in docker: unexpected $1" >&2; exit 2 ;;\n'
                        'esac\n')
            r = c.run('--aab')
            self.assertEqual(0, r.returncode, r.stderr)
            with open(os.path.join(c.t, 'build-sh.argv')) as f:
                self.assertEqual('qml arm64-v8a release-unsigned-aab\n', f.read())
            out = os.path.join(c.area, 'out')
            dirs = [d for d in os.listdir(out) if os.path.isdir(os.path.join(out, d))]
            self.assertEqual(1, len(dirs), dirs)
            self.assertTrue(dirs[0].endswith('-' + commit[:9]), dirs)
            d = os.path.join(out, dirs[0])
            self.assertEqual(['Platurum-1.2.3-arm64-v8a-release-unsigned-aab.txt',
                              'Platurum-1.2.3-arm64-v8a-release-unsigned.aab'], sorted(os.listdir(d)))
            dest = os.path.join(d, 'Platurum-1.2.3-arm64-v8a-release-unsigned.aab')
            with open(dest) as f:
                self.assertEqual('bundle\n', f.read())
            with open(os.path.join(d, 'Platurum-1.2.3-arm64-v8a-release-unsigned-aab.txt')) as f:
                record = f.read().splitlines()
            # 102030: ((1 * 100 + 2) * 100 + 3) * 10 + 0, the bundle's digit (D2 of track aab-build's plan v1)
            self.assertEqual([f'aab: {dest}',
                              f'ref: platurum  commit: {commit}  with-diff: none  arch: arm64-v8a  mode: release-unsigned-aab'],
                             record[:2])
            self.assertEqual('package: app.platurum.wallet  versionName: 1.2.3  versionCode: 102030', record[4])
            self.assertIn(f'\naab: {dest}\n', r.stdout)


AAB_ENTRIES = os.path.join(ROOT, 'contrib', 'platurum', 'release', 'aab-entries.py')
BUILD_SH = os.path.join(ROOT, 'contrib', 'android', 'build.sh')
BUILD_TOOLS_UTIL = os.path.join(ROOT, 'contrib', 'build_tools_util.sh')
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

    def test_no_escape_sequence_reaches_the_terminal(self):
        """fix round 1 (review A finding 2): the entry names are the networked build container's — every refusal that
        names one (every site that prints a name, and a name twice in one archive) shows ESC and BEL as \\x1b and \\x07"""
        evil = 'x\x1b]52;c;eA==\x07y'
        shown = 'x\\x1b]52;c;eA==\\x07y'
        u, sig = self.UNSIGNED, self.SIGNATURE
        cases = (
            ('META-INF entry beyond the signature', {**u, **sig, 'META-INF/' + evil: b'x'}, None,
             f'the signed bundle holds META-INF/{shown} beyond its signature'),
            ('entry added outside META-INF', {**u, **sig, 'base/' + evil: b'x'}, None,
             f'the signed bundle holds base/{shown}, which the unsigned one does not'),
            ('META-INF entry in the unsigned bundle', {**u, **sig}, {**u, 'META-INF/' + evil: b'm'},
             f'the unsigned bundle holds META-INF/{shown}'),
            ('entry dropped', {**u, **sig}, {**u, 'base/' + evil: b'z'}, f'base/{shown} is missing from the signed bundle'),
            ('entry changed', {**u, **sig, 'base/' + evil: b'1'}, {**u, 'base/' + evil: b'2'},
             f'base/{shown} differs in the signed bundle'),
            ('a name twice', {**u, **sig}, 'twice', f'holds the entry base/{shown} twice'))
        for what, signed, unsigned, text in cases:
            with self.subTest(what=what):
                if unsigned == 'twice':
                    with tempfile.TemporaryDirectory() as tmp:
                        a, s = os.path.join(tmp, 'u.aab'), os.path.join(tmp, 's.aab')
                        with warnings.catch_warnings():
                            warnings.simplefilter('ignore')   # zipfile warns about the duplicate name it writes
                            with zipfile.ZipFile(a, 'w') as z:
                                z.writestr('base/' + evil, b'1')
                                z.writestr('base/' + evil, b'2')
                        self._zip(s, signed)
                        r = subprocess.run([sys.executable, '-I', AAB_ENTRIES, a, s], capture_output=True, text=True,
                                           timeout=60)
                else:
                    r = self._run(signed, unsigned)
                self.assertEqual((0, 0), (r.stderr.count('\x1b'), r.stderr.count('\x07')), ascii(r.stderr))
                self.assertEqual((1, ''), (r.returncode, r.stdout))
                self.assertIn('aab-entries: refused: ', r.stderr)
                self.assertIn(text, r.stderr)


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
        # BR-260 (track cloud-play, plan v2 D3): the one -e, the build variant, a value build.sh checked (play|libre)
        self.assertEqual(['PLATURUM_VARIANT="$PLATURUM_VARIANT"'], re.findall(r' -e (\S+)', run))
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


class TestBuildShReleaseMounts(unittest.TestCase):
    """fix round 1 (review A finding 6; behaviour, not a linter): the real contrib/android/build.sh in a temporary tree
    (with the real contrib/build_tools_util.sh it sources), a stand-in docker on PATH that records each call's argv, no
    terminal: the docker run of the two build types build-release-apk.sh uses mounts the tree and its .gradle cache
    only — no $HOME/.keystore; the signed type "release" (never used by build-release-apk.sh) mounts it, the control
    that the stand-in sees every flag build.sh adds"""

    def _docker_run_mounts(self, tmp, mode):
        tree = os.path.join(tmp, 'tree-' + mode)
        os.makedirs(os.path.join(tree, 'contrib', 'android'))
        shutil.copy(BUILD_SH, os.path.join(tree, 'contrib', 'android', 'build.sh'))
        shutil.copy(BUILD_TOOLS_UTIL, os.path.join(tree, 'contrib', 'build_tools_util.sh'))
        bindir = os.path.join(tmp, 'bin-' + mode)
        os.makedirs(bindir)
        with open(os.path.join(bindir, 'docker'), 'w', encoding='utf-8') as f:
            f.write('#!/bin/bash\n'
                    f'printf "%s\\0" "$@" > "{tmp}/docker-{mode}-$1.argv"\n')
        os.chmod(os.path.join(bindir, 'docker'), 0o755)
        home = os.path.join(tmp, 'home')
        os.makedirs(home, exist_ok=True)
        r = subprocess.run(['bash', os.path.join(tree, 'contrib', 'android', 'build.sh'), 'qml', 'arm64-v8a', mode],
                           cwd=tree, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                           start_new_session=True,   # no controlling terminal: build.sh adds no -it
                           env={'PATH': bindir + os.pathsep + os.environ['PATH'], 'HOME': home})
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)
        with open(os.path.join(tmp, f'docker-{mode}-run.argv'), encoding='utf-8') as f:
            argv = f.read().split('\0')[:-1]
        return tree, home, argv

    def test_no_keystore_mount_in_the_release_build_types(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            for mode in ('release-unsigned', 'release-unsigned-aab', 'release'):
                with self.subTest(mode=mode):
                    tree, home, argv = self._docker_run_mounts(tmp, mode)
                    root = f'{tree}/contrib/android/../..'   # build.sh's PROJECT_ROOT, as it spells it
                    want = [f'{root}:/home/user/wspace/electrum', f'{root}/.buildozer/.gradle:/home/user/.gradle']
                    if mode == 'release':
                        want.append(f'{home}/.keystore:/home/user/.keystore')
                    self.assertEqual(want, [argv[i + 1] for i, a in enumerate(argv) if a == '-v'])
                    self.assertEqual(mode == 'release', any('.keystore' in a for a in argv))
                    self.assertEqual(['./contrib/android/make_apk.sh', 'qml', 'arm64-v8a', mode], argv[-4:])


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

    def test_build_abi_narrows_the_spec_mask_to_its_abi(self):
        """linter (reads make_apk.sh and the spec as text). Track build-guards (plan v1 D1): make_apk.sh's APP_ANDROID_ADD_JARS is the spec's android.add_jars with
        platform/*/ narrowed to build-$arch, and buildozer's interpolation (a ConfigParser, the env value set raw, as
        buildozer's set_config_token_from_env does) turns it into the dist's path; paths typed by hand"""
        with open(MAKE_APK, encoding='utf-8') as f:
            exports = re.findall(r'^    export APP_ANDROID_ADD_JARS="([^"]*)"$', f.read(), re.M)
        self.assertEqual(1, len(exports), exports)
        raw = configparser.ConfigParser(allow_no_value=True, interpolation=None)
        raw.read(SPEC, encoding='utf-8')
        self.assertEqual(raw.get('app', 'android.add_jars').replace('/platform/*/', '/platform/build-$arch/'), exports[0])
        for name, want in ((None, '.buildozer/android/platform/build-arm64-v8a/build/libs_collections/Electrum/jar/*.jar'),
                           ('wallet', '.buildozer/android/platform/build-arm64-v8a/build/libs_collections/wallet/jar/*.jar')):
            with self.subTest(name=name):
                config = configparser.ConfigParser(allow_no_value=True)
                config.read(SPEC, encoding='utf-8')
                if name:
                    config.set('app', 'package.name', name)
                config.set('app', 'android.add_jars', exports[0].replace('$arch', 'arm64-v8a'))
                self.assertEqual(want, config.get('app', 'android.add_jars'))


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
echo "${{APP_ANDROID_ADD_JARS-unset}}" >> "{tmp}/jars.log"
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

    def test_each_build_takes_the_qt_jars_of_its_own_abi(self):
        """linter (cuts make_apk.sh out of its text). BR-390 (audit A-02, track build-guards plan v1 D1): every build_abi call exports the Qt jar mask of ITS ABI,
        the dist left to buildozer (%(package.name)s): never the spec's platform/*/, which took the jars of every ABI in
        the cache. Expected lines typed by hand."""
        mask = '.buildozer/android/platform/build-{}/build/libs_collections/%(package.name)s/jar/*.jar\n'
        for args, want in (
                (('arm64-v8a', 'debug'), mask.format('arm64-v8a')),
                (('x86_64', 'debug'), mask.format('x86_64')),
                (('arm64-v8a', 'release-unsigned'), mask.format('arm64-v8a')),
                (('all', 'release-unsigned'), mask.format('armeabi-v7a') + mask.format('arm64-v8a') + mask.format('x86_64')),
                (('arm64-v8a', 'release-unsigned-aab'), mask.format('arm64-v8a'))):
            with self.subTest(args=args), tempfile.TemporaryDirectory() as tmp:
                r, _, _ = self._run_identity_to_dispatch(tmp, *args)
                self.assertEqual(0, r.returncode, r.stderr)
                with open(os.path.join(tmp, 'jars.log')) as f:
                    self.assertEqual(want, f.read())


class TestReleaseQtJarsOfThisAbi(unittest.TestCase):
    """BR-390 (audit A-02, track build-guards plan v1 D2, check E3/E4): the real build-release-apk.sh refuses a build
    whose log names another ABI's libs_collections, or whose dist packs a jar that is not this ABI's (sha256); the files
    the networked container wrote are read through no link, as regular files only, under names of one path element"""

    PLATFORM = STANDIN_PLATFORM
    LIBS = STANDIN_PLATFORM + '/dists/wallet/src/main/libs'
    COLL = STANDIN_PLATFORM + '/build/libs_collections/wallet/jar'
    NOT_IN_COLL = "the packed jar Qt6Android.jar is not a regular file of this ABI's collection {c}/" + COLL

    def _build(self, extra, *, expect_ok=False):
        with tempfile.TemporaryDirectory() as tmp:
            c = _ClonePrep(os.path.realpath(tmp))
            outside = os.path.join(c.t, 'outside.jar')   # a file outside the clone nobody may read: no read permission
            with open(outside, 'w') as f:
                f.write('outside\n')
            os.chmod(outside, 0)
            c.write_build_sh(extra.replace('@OUTSIDE@', outside))
            c.git('commit', '-q', '-am', 'c2', cwd=c.repo)
            r = c.run()
            stored = [n for _, _, fs in os.walk(os.path.join(c.area, 'out')) for n in fs if n.endswith('.apk')]
            if expect_ok:
                self.assertEqual((0, 1), (r.returncode, len(stored)), r.stderr)
            else:
                self.assertEqual((1, []), (r.returncode, stored), r.stderr)
                self.assertEqual(0, c.docker_runs())
                self.assertNotIn('(exit ', r.stderr)   # a die of the check, not the ERR trap of a failed read
            return r, c.clone

    def test_a_log_that_names_another_abi_is_refused(self):
        cases = (
            # one --add-jar of the p4a command of the 1.0.2 bundle's log (build-2026-12-03-162412-arm64-v8a-aab.log:2943),
            # recorded: the x86_64 collection the shared mask added
            ('x86_64',
             "echo \"'--add-jar', '/home/user/wspace/electrum/.buildozer/android/platform/build-x86_64/build/"
             "libs_collections/wallet/jar/Qt6Android.jar'\"\n",
             "FAILED at step 'check the Qt jars came from this ABI's wallet dist': the build log names "
             "libs_collections of another ABI: build-x86_64\n"),
            # review B F3: the same line typed with armeabi-v7a, an ABI name with '-' as arm64-v8a has — plan D2(a)
            # refuses any ABI but this one, from no list of names
            ('armeabi-v7a',
             "echo \"'--add-jar', '/home/user/wspace/electrum/.buildozer/android/platform/build-armeabi-v7a/build/"
             "libs_collections/wallet/jar/Qt6Android.jar'\"\n",
             "FAILED at step 'check the Qt jars came from this ABI's wallet dist': the build log names "
             "libs_collections of another ABI: build-armeabi-v7a\n"))
        for other, extra, text in cases:
            with self.subTest(other=other):
                r, _ = self._build(extra)
                self.assertIn(text, r.stderr)

    def test_a_packed_jar_of_other_bytes_is_refused(self):
        cases = (
            ('Qt6Android.jar',
             f'echo "x86_64 Qt6Android" > {self.LIBS}/Qt6Android.jar\n',
             "the packed jar Qt6Android.jar differs from {c}/" + self.COLL + "/Qt6Android.jar (sha256)\n"),
            # review B F2: the second jar build.gradle lists — every packed jar is compared, not the first alone
            ('Qt6AndroidQuick.jar',
             f'echo "x86_64 Qt6AndroidQuick" > {self.LIBS}/Qt6AndroidQuick.jar\n',
             "the packed jar Qt6AndroidQuick.jar differs from {c}/" + self.COLL + "/Qt6AndroidQuick.jar (sha256)\n"))
        for jar, extra, text in cases:
            with self.subTest(jar=jar):
                r, clone = self._build(extra)
                self.assertIn(text.format(c=clone), r.stderr)

    def test_the_container_s_files_are_read_through_no_link(self):
        cases = (
            ('collection jar a link to the packed copy (equal bytes)',
             f'ln -sf "$PWD/{self.LIBS}/Qt6Android.jar" {self.COLL}/Qt6Android.jar\n',
             self.NOT_IN_COLL),
            ('collection jar a link out of the clone',
             f'ln -sf "@OUTSIDE@" {self.COLL}/Qt6Android.jar\n',
             self.NOT_IN_COLL),
            ('packed jar a link out of the clone',
             f'ln -sf "@OUTSIDE@" {self.LIBS}/Qt6Android.jar\n',
             'the packed jar {c}/' + self.LIBS + '/Qt6Android.jar is no regular file'),
            ('the collection directory a link',
             f'rm -r {self.COLL}; ln -s "$PWD/{self.LIBS}" {self.COLL}\n',
             '{c}/' + self.COLL + ' is no directory of the clone reached without a symbolic link'),
            ('the platform directory a link',
             f'mv {self.PLATFORM} {self.PLATFORM}.real; ln -s "$PWD/{self.PLATFORM}.real" {self.PLATFORM}\n',
             '{c}/' + self.PLATFORM + '/dists/wallet is no directory of the clone reached without a symbolic link'),
            # review A F1 / B F4: the packed jars' directory moved out of the clone, a link in its place (same bytes)
            ('the libs directory a link out of the clone',
             f'mv {self.LIBS} "$(dirname "@OUTSIDE@")/libs"; ln -s "$(dirname "@OUTSIDE@")/libs" {self.LIBS}\n',
             '{c}/' + self.LIBS + ' is no directory of the clone reached without a symbolic link'),
            ('build.gradle a link',
             f'mv {self.PLATFORM}/dists/wallet/build.gradle build.gradle.real; '
             f'ln -s "$PWD/build.gradle.real" {self.PLATFORM}/dists/wallet/build.gradle\n',
             '{c}/' + self.PLATFORM + '/dists/wallet/build.gradle is no regular file'),
            ('a packed jar that is a FIFO',
             f'rm {self.LIBS}/Qt6Android.jar; mkfifo {self.LIBS}/Qt6Android.jar\n',
             'the packed jar {c}/' + self.LIBS + '/Qt6Android.jar is no regular file'),
            ('a name of two path elements',
             f"echo \"    implementation files('src/main/libs/../../../../../../outside.jar')\" >> "
             f"{self.PLATFORM}/dists/wallet/build.gradle\n",
             '{c}/' + self.PLATFORM + "/dists/wallet/build.gradle packs a jar of an unexpected name: "
             "../../../../../../outside.jar"),
            ('no jar packed',
             f'echo "dependencies {{}}" > {self.PLATFORM}/dists/wallet/build.gradle\n',
             '{c}/' + self.PLATFORM + '/dists/wallet/build.gradle packs no jar of src/main/libs'))
        for what, extra, text in cases:
            with self.subTest(what=what):
                r, clone = self._build(extra)
                self.assertIn(text.format(c=clone) + '\n', r.stderr)

    def test_a_stale_jar_the_dist_does_not_pack_is_not_read(self):
        # p4a never cleans src/main/libs: a jar of an earlier build that build.gradle does not name is not packed
        self._build(f'echo "x86_64 Old" > {self.LIBS}/Qt6AndroidOld.jar; ln -sf "@OUTSIDE@" {self.LIBS}/Stale.jar\n',
                    expect_ok=True)


if __name__ == '__main__':
    unittest.main()
