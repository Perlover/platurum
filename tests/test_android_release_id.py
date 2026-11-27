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
import types
import unittest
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
        self.assertIn('if [[ "$3" == "release" || "$3" == "release-unsigned" ]] ; then\n', block)
        self.assertIn('    export APP_PACKAGE_DOMAIN=app.platurum\n    export APP_PACKAGE_NAME=wallet\n', block)

    def test_every_abi_goes_through_build_abi(self):
        self.assertEqual(1, self.src.count('make $TARGET'))
        self.assertIn('make $TARGET', _shell_function(self.src, 'build_abi'))
        for call in ('    build_abi armeabi-v7a\n', '    build_abi arm64-v8a\n', '    build_abi x86_64\n',
                     '    build_abi "$2"\n'):
            self.assertEqual(1, self.src.count(call), call)
        calls = [line for line in self.src.splitlines()
                 if 'get_apk_versioncode.py' in line and not line.lstrip().startswith('#')]
        self.assertEqual(2, len(calls))  # the release and the test scheme, both inside build_abi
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
    if [ "{1 if make_creates else 0}" = 1 ]; then echo fresh > "$PROJECT_ROOT/dist/wallet-1.2.3-arm64-v8a-$RELEASE_MODE.apk"; fi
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
echo fresh > "{dist}/$name-1.2.3-$APP_ANDROID_ARCHS-$mode.apk"
''')
        os.chmod(os.path.join(bindir, 'make'), 0o755)
        start = self.src.index('\nexport APP_PACKAGE_DOMAIN=app.platurum.test\n') + 1
        segment = self.src[start:self.src.index('\npopd\n', start) + 1]
        harness = f'''set -e
fail() {{ echo "FAIL: $*" >&2; exit 1; }}
info() {{ echo "INFO: $*"; }}
PROJECT_ROOT="{project}"
CONTRIB_ANDROID="{contrib_android}"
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
                  'Platurum-1.2.3-x86_64-release-unsigned.apk'])):
            with self.subTest(args=args), tempfile.TemporaryDirectory() as tmp:
                r, got_log, got_files = self._run_identity_to_dispatch(tmp, *args)
                self.assertEqual((0, make_log, files), (r.returncode, got_log, got_files), r.stderr)


if __name__ == '__main__':
    unittest.main()
