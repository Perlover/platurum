"""Platurum, track cloud-play (BR-260 slice 2b), plan v2 D3/D4 + edits E14, N6, N9: the build variant, PLATURUM_VARIANT=play|libre.

- L2 (linter: make_apk.sh is read as text and its two functions spec_list and variant_env are cut out and run in bash): play needs the
  Play directory and gives buildozer its gradle dependency, AndroidX and the glue's source directory; libre adds the directory to the
  spec's source.exclude_dirs (byte-equal with the directory present or absent, no empty element) and nothing else; unset or misspelt →
  no build; the Google Play bundle is never libre.
- B (behaviour): the real contrib/android/build.sh with a stand-in docker: the variant reaches the container as its one -e; a misspelt one
  stops the build before docker.
- V1 (behaviour): the real contrib/platurum/build-test-apk.sh --verify-only with a stand-in docker printing the verification of the real
  play and libre test APKs of this track (recorded under .apk-build/evidence/cloud-play/): each passes as itself, each is refused as the
  other variant, and a verification without one of the variant's lines is refused. A libre verification in which exactly ONE Google
  element is present (the Play Python package, AndroidX, the glue class — each alone) is refused with its own line by both scripts
  (fix round 1: review A's hold P1, review B's B-F3 and its rows); the release script's libre output is the release fixture with its
  variant lines set to zero by hand (no libre release APK was built).

Expected values are typed from plan v2 (the coordinate, the keys) and from buildozer_qml.spec's source.exclude_dirs as written there at
1022ef8dd (typed by hand below), never from make_apk.sh.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAKE_APK = os.path.join(ROOT, 'contrib', 'android', 'make_apk.sh')
BUILD_SH = os.path.join(ROOT, 'contrib', 'android', 'build.sh')
BUILD_TOOLS_UTIL = os.path.join(ROOT, 'contrib', 'build_tools_util.sh')
SPEC = os.path.join(ROOT, 'contrib', 'android', 'buildozer_qml.spec')
PLAY = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'play')
TEST_SCRIPT = os.path.join(ROOT, 'contrib', 'platurum', 'build-test-apk.sh')

COORDINATE = 'com.google.android.gms:play-services-auth:21.2.0'
SPEC_EXCLUDE_DIRS = [
    'bin', 'build', 'dist', 'contrib', 'env', 'tests', 'fastlane', 'electrum/www', 'electrum/scripts', 'electrum/utils',
    'electrum/gui/qt', 'electrum/gui/qml/components', 'electrum/plugins/trustedcoin/qml', 'electrum/plugins/psbt_nostr/qml',
    'electrum/plugins/audio_modem', 'electrum/plugins/bitbox02', 'electrum/plugins/coldcard', 'electrum/plugins/digitalbitbox',
    'electrum/plugins/jade', 'electrum/plugins/keepkey', 'electrum/plugins/ledger', 'electrum/plugins/nwc',
    'electrum/plugins/payserver', 'electrum/plugins/revealer', 'electrum/plugins/safe_t', 'electrum/plugins/swapserver',
    'electrum/plugins/timelock_recovery', 'electrum/plugins/trezor', 'electrum/plugins/watchtower', 'packages/qdarkstyle',
    'packages/qtpy', 'packages/bin', 'packages/share', 'packages/pkg_resources', 'packages/setuptools']


def _shell_function(src, name):
    start = src.index(f'\n{name}() {{\n') + 1
    end = src.index('\n}\n', start) + 3
    return src[start:end]


class TestVariantEnv(unittest.TestCase):
    """linter: reads make_apk.sh as text; the two functions it cuts out run in bash"""

    def run_variant(self, tmp, variant, *, play='copy', build_type='debug', deps=None):
        project = os.path.join(tempfile.mkdtemp(dir=tmp), 'project')
        contrib_android = os.path.join(project, 'contrib', 'android')
        os.makedirs(contrib_android)
        shutil.copy(SPEC, os.path.join(contrib_android, 'buildozer_qml.spec'))
        if play == 'copy':
            shutil.copytree(PLAY, os.path.join(project, 'electrum', 'gui', 'qml', 'play'),
                            ignore=shutil.ignore_patterns('__pycache__'))
            if deps is not None:
                with open(os.path.join(project, 'electrum', 'gui', 'qml', 'play', 'gradle.dependencies'), 'w') as f:
                    f.write(deps)
        with open(MAKE_APK, encoding='utf-8') as f:
            src = f.read()
        self.assertIn('\nvariant_env "$3"\n\npushd "$CONTRIB_ANDROID"\n', src)  # N9: the call before pushd
        harness = (f'set -e\nfail() {{ echo "FAIL: $*" >&2; exit 1; }}\ninfo() {{ echo "INFO: $*" >&2; }}\n'
                   f'PROJECT_ROOT="{project}"\nCONTRIB_ANDROID="{contrib_android}"\nELEC_APK_GUI=qml\n'
                   'PLAY_DIR=electrum/gui/qml/play\nVARIANT_SUFFIX=""\n'
                   + _shell_function(src, 'spec_list') + _shell_function(src, 'variant_env')
                   + 'variant_env "$1"\nenv | grep "^APP_" | sort\necho "SUFFIX=$VARIANT_SUFFIX"\n')
        env = {'PATH': os.environ['PATH'], 'HOME': tmp}
        if variant is not None:
            env['PLATURUM_VARIANT'] = variant
        r = subprocess.run(['bash', '-c', harness, 'harness', build_type], capture_output=True, text=True, timeout=60, env=env)
        return r.returncode, r.stdout, r.stderr

    def test_l2_play(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, out, err = self.run_variant(tmp, 'play')
        self.assertEqual((0, f'APP_ANDROID_ADD_SRC=electrum/gui/qml/java_classes/,electrum/gui/qml/play/java/\n'
                             f'APP_ANDROID_ENABLE_ANDROIDX=True\nAPP_ANDROID_GRADLE_DEPENDENCIES={COORDINATE}\nSUFFIX=\n'),
                         (rc, out), err)

    def test_l2_libre_with_and_without_the_directory(self):
        want = 'APP_SOURCE_EXCLUDE_DIRS=' + ','.join(SPEC_EXCLUDE_DIRS + ['electrum/gui/qml/play']) + '\nSUFFIX=-libre\n'
        with tempfile.TemporaryDirectory() as tmp:
            got = [self.run_variant(tmp, 'libre', play=p)[:2] for p in ('copy', 'absent')]
        self.assertEqual([(0, want), (0, want)], got)
        self.assertNotIn(',,', want)

    def test_l2_refusals(self):
        rows = {
            'play without the directory': ('play', dict(play='absent'), 'is missing or incomplete'),
            'play with two dependencies': ('play', dict(deps=COORDINATE + '\nother:thing:1.0\n'), 'exactly one'),
            'play with a malformed dependency': ('play', dict(deps='play-services-auth\n'), 'exactly one'),
            'unset': (None, {}, 'must be play or libre'),
            'Libre': ('Libre', {}, 'must be play or libre'),
            'libre bundle': ('libre', dict(build_type='release-unsigned-aab'), 'always the play build'),
        }
        got, want = {}, {}
        with tempfile.TemporaryDirectory() as tmp:
            for label, (variant, kw, text) in rows.items():
                rc, out, err = self.run_variant(tmp, variant, **kw)
                got[label] = (rc, out, text in err)
                want[label] = (1, '', True)
        self.assertEqual(want, got)


class TestBuildShVariant(unittest.TestCase):
    """behaviour: the real build.sh in a temporary tree, a stand-in docker recording each call's argv"""

    def run_build_sh(self, tmp, variant):
        tree = os.path.join(tmp, 'tree-' + str(variant))
        os.makedirs(os.path.join(tree, 'contrib', 'android'))
        shutil.copy(BUILD_SH, os.path.join(tree, 'contrib', 'android', 'build.sh'))
        shutil.copy(BUILD_TOOLS_UTIL, os.path.join(tree, 'contrib', 'build_tools_util.sh'))
        bindir = os.path.join(tmp, 'bin-' + str(variant))
        os.makedirs(bindir)
        with open(os.path.join(bindir, 'docker'), 'w', encoding='utf-8') as f:
            f.write('#!/bin/bash\n' f'printf "%s\\0" "$@" > "{tmp}/docker-{variant}-$1.argv"\n')
        os.chmod(os.path.join(bindir, 'docker'), 0o755)
        env = {'PATH': bindir + os.pathsep + os.environ['PATH'], 'HOME': tmp}
        if variant is not None:
            env['PLATURUM_VARIANT'] = variant
        r = subprocess.run(['bash', os.path.join(tree, 'contrib', 'android', 'build.sh'), 'qml', 'arm64-v8a', 'debug'],
                           cwd=tree, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                           start_new_session=True, env=env)
        argv_file = os.path.join(tmp, f'docker-{variant}-run.argv')
        argv = None
        if os.path.exists(argv_file):
            with open(argv_file, encoding='utf-8') as f:
                argv = f.read().split('\0')[:-1]
        return r.returncode, argv

    def test_the_variant_is_the_one_e_and_a_misspelt_one_stops_before_docker(self):
        with tempfile.TemporaryDirectory() as tmp:
            got = {}
            for variant in (None, 'play', 'libre', 'Play', ''):
                rc, argv = self.run_build_sh(tmp, variant)
                got[repr(variant)] = (rc, None if argv is None else [argv[i + 1] for i, a in enumerate(argv) if a == '-e'])
        self.assertEqual({'None': (0, ['PLATURUM_VARIANT=play']), "'play'": (0, ['PLATURUM_VARIANT=play']),
                          "'libre'": (0, ['PLATURUM_VARIANT=libre']), "'Play'": (1, None),
                          "''": (0, ['PLATURUM_VARIANT=play'])}, got)


# The verification output of the real test APKs of this track (build-test-apk.sh's container, 01.12.2026, base 1022ef8dd + the track):
# B1 play x86_64 (.apk-build/out/Platurum-test-2026-12-01-202150-x86_64-1022ef8dd-wd.apk) and B2 libre x86_64
# (…-204027-x86_64-1022ef8dd-wd-libre.apk), recorded in .apk-build/evidence/cloud-play/builds/verify/B1-as-play.out, B2-as-libre.out;
# BR-426 (track crash-v56-426): their pyjnius section added — 0 in both, measured on the two APKs 05.12.2026 (before the patch)
# (BR-458, track emu-harness, plan v1 P10 + check E9/E10/E17: both recordings carry the harness section a test build
# without --emulator prints, added by hand; scan_control = the lines carrying ELECTRUM_VERSION (review round 1 R5): 10,
# measured 06.12.2026 on the test APK …-210824-arm64-v8a-ec9dd25fb)
# (BR-640, track android-490, plan v3 D6: both recordings carry the toolchain section added by hand, the values of plan v3
# D1; the trees of these cells carry the two recipes, tests/test_android_release_id.py toolchain_recipes. Review B I4: its
# kotlin_referenced line typed from the records of the track's real builds, 19.12.2026 — 901 for play
# (Platurum-test-2026-12-19-130020-arm64-v8a-07a48bbb7.txt), 0 for libre (…-113136-arm64-v8a-602bc0ba5-wd-libre.txt))
RECORDED_PLAY = "### aapt badging\npackage: name='app.platurum.test.electrum' versionCode='45408044' versionName='1.0.1' platformBuildVersionName='16' platformBuildVersionCode='36' compileSdkVersion='36' compileSdkVersionCodename='16'\napplication-label:'Platurum'\napplication-icon-160:'res/mipmap-anydpi-v26/icon.xml'\napplication-icon-240:'res/mipmap-anydpi-v26/icon.xml'\napplication-icon-320:'res/mipmap-anydpi-v26/icon.xml'\napplication-icon-480:'res/mipmap-anydpi-v26/icon.xml'\napplication-icon-65534:'res/mipmap-anydpi-v26/icon.xml'\napplication: label='Platurum' icon='res/mipmap-anydpi-v26/icon.xml'\n### aapt permissions\nuses-permission: name='android.permission.INTERNET'\nuses-permission: name='android.permission.CAMERA'\nuses-permission: name='android.permission.WRITE_EXTERNAL_STORAGE'\nuses-permission: name='android.permission.POST_NOTIFICATIONS'\nuses-permission: name='android.permission.USE_BIOMETRIC'\nuses-permission: name='android.permission.ACCESS_NETWORK_STATE'\nuses-permission: name='android.permission.RECEIVE_BOOT_COMPLETED'\nuses-permission: name='android.permission.REQUEST_IGNORE_BATTERY_OPTIMIZATIONS'\nuses-permission: name='android.permission.FOREGROUND_SERVICE'\nuses-permission: name='android.permission.FOREGROUND_SERVICE_DATA_SYNC'\nuses-permission: name='android.permission.WAKE_LOCK'\n### aapt resources\ndrawable/icon\ndrawable/platurum_icon_background\ndrawable/platurum_icon_foreground\ndrawable/platurum_icon_monochrome\ndrawable/platurum_launch_mark_anim\ndrawable/platurum_notification_icon\nmipmap/icon\nmipmap/icon_round\n### packaged QML (assets/private.tar)\nclassic_qml 0\nclassic_plugin_qml 0\nm3_qml 161\nfork_catalogs 34\nfork_catalog_ru 1\n### variant (BR-260)\nplay_python 5\nplay_init 1\ngms_dex 3\ngms_identity_dex 2\nandroidx_dex 2\nglue_dex 1\n### harness (BR-458)\ntestkit 0\ntestkit_init 0\ntestkit_marker 0\nfault_markers 0\nscan_control 10\n### pyjnius (BR-426)\nbound_methods 0\n### toolchain (BR-640)\ncpython 3.14.10\nopenssl 3.5.9\nkotlin_referenced 901\nkotlin_missing 0\n### apksigner\nSigner #1 certificate DN: CN=mqttserver.ibm.com, OU=ID, O=IBM, L=Hursley, ST=Hants, C=GB\nSigner #1 certificate SHA-256 digest: 359bc3d796650122d74640818821ab0fe0d569293bfde63d133cee3e3181fddd\nSigner #1 certificate SHA-1 digest: dd0e64025b429e4e7f168838007153cdbcbb2052\nSigner #1 certificate MD5 digest: 4f044e5bb8741d9fdaf9288b84eea26c\n### keytool\n\t SHA256: 35:9B:C3:D7:96:65:01:22:D7:46:40:81:88:21:AB:0F:E0:D5:69:29:3B:FD:E6:3D:13:3C:EE:3E:31:81:FD:DD\n"
RECORDED_LIBRE = "### aapt badging\npackage: name='app.platurum.test.electrum' versionCode='45408044' versionName='1.0.1' platformBuildVersionName='16' platformBuildVersionCode='36' compileSdkVersion='36' compileSdkVersionCodename='16'\napplication-label:'Platurum'\napplication-icon-160:'res/mipmap-anydpi-v26/icon.xml'\napplication-icon-240:'res/mipmap-anydpi-v26/icon.xml'\napplication-icon-320:'res/mipmap-anydpi-v26/icon.xml'\napplication-icon-480:'res/mipmap-anydpi-v26/icon.xml'\napplication-icon-65534:'res/mipmap-anydpi-v26/icon.xml'\napplication: label='Platurum' icon='res/mipmap-anydpi-v26/icon.xml'\n### aapt permissions\nuses-permission: name='android.permission.INTERNET'\nuses-permission: name='android.permission.CAMERA'\nuses-permission: name='android.permission.WRITE_EXTERNAL_STORAGE'\nuses-permission: name='android.permission.POST_NOTIFICATIONS'\nuses-permission: name='android.permission.USE_BIOMETRIC'\nuses-permission: name='android.permission.ACCESS_NETWORK_STATE'\nuses-permission: name='android.permission.RECEIVE_BOOT_COMPLETED'\nuses-permission: name='android.permission.REQUEST_IGNORE_BATTERY_OPTIMIZATIONS'\nuses-permission: name='android.permission.FOREGROUND_SERVICE'\nuses-permission: name='android.permission.FOREGROUND_SERVICE_DATA_SYNC'\nuses-permission: name='android.permission.WAKE_LOCK'\n### aapt resources\ndrawable/icon\ndrawable/platurum_icon_background\ndrawable/platurum_icon_foreground\ndrawable/platurum_icon_monochrome\ndrawable/platurum_launch_mark_anim\ndrawable/platurum_notification_icon\nmipmap/icon\nmipmap/icon_round\n### packaged QML (assets/private.tar)\nclassic_qml 0\nclassic_plugin_qml 0\nm3_qml 161\nfork_catalogs 34\nfork_catalog_ru 1\n### variant (BR-260)\nplay_python 0\nplay_init 0\ngms_dex 0\ngms_identity_dex 0\nandroidx_dex 0\nglue_dex 0\n### harness (BR-458)\ntestkit 0\ntestkit_init 0\ntestkit_marker 0\nfault_markers 0\nscan_control 10\n### pyjnius (BR-426)\nbound_methods 0\n### toolchain (BR-640)\ncpython 3.14.10\nopenssl 3.5.9\nkotlin_referenced 0\nkotlin_missing 0\n### apksigner\nSigner #1 certificate DN: CN=mqttserver.ibm.com, OU=ID, O=IBM, L=Hursley, ST=Hants, C=GB\nSigner #1 certificate SHA-256 digest: 359bc3d796650122d74640818821ab0fe0d569293bfde63d133cee3e3181fddd\nSigner #1 certificate SHA-1 digest: dd0e64025b429e4e7f168838007153cdbcbb2052\nSigner #1 certificate MD5 digest: 4f044e5bb8741d9fdaf9288b84eea26c\n### keytool\n\t SHA256: 35:9B:C3:D7:96:65:01:22:D7:46:40:81:88:21:AB:0F:E0:D5:69:29:3B:FD:E6:3D:13:3C:EE:3E:31:81:FD:DD\n"
AD_ID_LINE = "uses-permission: name='com.google.android.gms.permission.AD_ID'\n"


class TestVerifyOnlyVariant(unittest.TestCase):
    """behaviour: the real build-test-apk.sh --verify-only in a temporary repository (its catalogs: as many language files as the
    recorded APKs carry), a stand-in docker printing a recorded verification; and the real build-release-apk.sh --verify-only on the
    release fixture of tests/test_android_release_id.py"""
    maxDiff = None

    def run_test_script(self, tmp, output, variant):
        tree = os.path.join(tmp, 'tree')
        if not os.path.exists(tree):
            po = os.path.join(tree, 'contrib', 'platurum', 'locale', 'po')
            os.makedirs(po)
            for i in range(34):  # fork_catalogs 34 in the recorded outputs
                open(os.path.join(po, f'l{i:02d}_XX.po'), 'w').close()
            shutil.copy(TEST_SCRIPT, os.path.join(tree, 'contrib', 'platurum', 'build-test-apk.sh'))
            from tests.test_android_release_id import toolchain_recipes
            toolchain_recipes(tree)   # BR-640: the recipes the script reads its expected toolchain from
            for cmd in (['git', 'init', '-q'], ['git', 'add', '-A'],
                        ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', 't']):
                subprocess.run(cmd, cwd=tree, check=True, capture_output=True, timeout=60)
            area = os.path.join(tmp, 'area')
            os.makedirs(area)
            open(os.path.join(area, 'android_debug.keystore'), 'w').close()
            os.makedirs(os.path.join(tmp, 'apk'))
            open(os.path.join(tmp, 'apk', 'Platurum.apk'), 'w').close()
            bindir = os.path.join(tmp, 'bin')
            os.makedirs(bindir)
            with open(os.path.join(bindir, 'docker'), 'w', encoding='utf-8') as f:
                f.write('#!/bin/bash\ncase "$1" in\n    image) exit 0 ;;\n'
                        f'    run) cat "{tmp}/verify.out" ;;\n    *) exit 2 ;;\nesac\n')
            os.chmod(os.path.join(bindir, 'docker'), 0o755)
        with open(os.path.join(tmp, 'verify.out'), 'w', encoding='utf-8') as f:
            f.write(output)
        r = subprocess.run(['bash', os.path.join(tree, 'contrib', 'platurum', 'build-test-apk.sh'), '--variant', variant,
                            '--ref', 'HEAD', '--verify-only', os.path.join(tmp, 'apk', 'Platurum.apk')],
                           capture_output=True, text=True, timeout=60,
                           env={'PATH': os.path.join(tmp, 'bin') + os.pathsep + os.environ['PATH'], 'HOME': tmp,
                                'PLATURUM_BUILD_DIR': os.path.join(tmp, 'area')})
        return r.returncode, (r.stdout + r.stderr)

    def test_v1_the_recorded_apks_as_themselves_and_as_the_other(self):
        # BR-226 (track invoice-test-label): a test build's launcher label is «Test Platurum»; the recordings predate it,
        # their two label lines are set to it by hand (each present once), the rest of each recording as recorded
        relabel = {"application-label:'Platurum'\n": "application-label:'Test Platurum'\n",
                   "application: label='Platurum' ": "application: label='Test Platurum' "}
        self.assertEqual([1] * 4, [rec.count(old) for rec in (RECORDED_PLAY, RECORDED_LIBRE) for old in relabel])
        play, libre = RECORDED_PLAY, RECORDED_LIBRE
        for old, new in relabel.items():
            play, libre = play.replace(old, new), libre.replace(old, new)
        rows = {
            # BR-226: a test APK labelled as the release is refused
            'play with the release label': (play.replace("application-label:'Test Platurum'\n", "application-label:'Platurum'\n"),
                                            'play', 1, "application-label is 'Platurum', expected 'Test Platurum'"),
            'play as play': (play, 'play', 0, 'verify OK (play)'),
            'libre as libre': (libre, 'libre', 0, 'verify OK (libre)'),
            'play as libre': (play, 'libre', 1, 'libre: gms_dex is 3, expected 0'),
            'libre as play': (libre, 'play', 1, 'play: the Authorization API (com/google/android/gms/auth/api/identity) is in no dex'),
            'play without its glue line': (play.replace('glue_dex 1\n', ''), 'play', 1, "printed no 'glue_dex' line"),
            'libre without its androidx line': (libre.replace('androidx_dex 0\n', ''), 'libre', 1, "printed no 'androidx_dex' line"),
            'play with AD_ID': (play.replace('### aapt resources', AD_ID_LINE + '### aapt resources'), 'play', 1,
                                'declares com.google.android.gms.permission.AD_ID'),
            'libre with AD_ID': (libre.replace('### aapt resources', AD_ID_LINE + '### aapt resources'), 'libre', 1,
                                 'declares com.google.android.gms.permission.AD_ID'),
            # one Google element alone in a libre APK (the libre check's later lines; gms_dex alone is 'play as libre' above)
            'libre with only the Play Python': (libre.replace('play_python 0\n', 'play_python 5\n'), 'libre', 1,
                                                'libre: play_python is 5, expected 0'),
            'libre with only AndroidX': (libre.replace('androidx_dex 0\n', 'androidx_dex 2\n'), 'libre', 1,
                                         'libre: androidx_dex is 2, expected 0'),
            'libre with only the glue': (libre.replace('glue_dex 0\n', 'glue_dex 1\n'), 'libre', 1,
                                         'libre: glue_dex is 1, expected 0'),
        }
        got, want = {}, {}
        with tempfile.TemporaryDirectory() as tmp:
            for label, (output, variant, rc, text) in rows.items():
                r_rc, out = self.run_test_script(tmp, output, variant)
                got[label] = (r_rc, text in out)
                want[label] = (rc, True)
        self.assertEqual(want, got)

    def test_v1_the_release_script(self):
        from tests.test_android_release_id import RELEASE_VERIFY_OUT, RELEASE_SCRIPT as REL, version_tree
        # the release fixture (play) turned libre by hand: its six variant lines, each present once, set to zero
        to_zero = {'gms_dex 1\n': 'gms_dex 0\n', 'gms_identity_dex 1\n': 'gms_identity_dex 0\n', 'androidx_dex 1\n': 'androidx_dex 0\n',
                   'glue_dex 1\n': 'glue_dex 0\n', 'play_python 5\n': 'play_python 0\n', 'play_init 1\n': 'play_init 0\n'}
        self.assertEqual([1] * len(to_zero), [RELEASE_VERIFY_OUT.count(line) for line in to_zero])
        libre = RELEASE_VERIFY_OUT
        for line, zero in to_zero.items():
            libre = libre.replace(line, zero)
        rows = {
            'play as play': (RELEASE_VERIFY_OUT, ['--variant', 'play'], 0, 'verify OK: app.platurum.wallet 1.2.3 (102033)'),
            'play as libre': (RELEASE_VERIFY_OUT, ['--variant', 'libre'], 1, 'libre: gms_dex is 1, expected 0'),
            'play with AD_ID': (RELEASE_VERIFY_OUT.replace('### aapt resources', AD_ID_LINE + '### aapt resources'),
                                ['--variant', 'play'], 1, 'declares com.google.android.gms.permission.AD_ID'),
            'a libre bundle': (RELEASE_VERIFY_OUT, ['--aab', '--variant', 'libre'], 1, 'always the play build'),
            'a misspelt variant': (RELEASE_VERIFY_OUT, ['--variant', 'Libre'], 1, 'must be play or libre'),
            'libre as libre': (libre, ['--variant', 'libre'], 0, 'verify OK: app.platurum.wallet 1.2.3 (102033)'),
            'libre with only the Play Python': (libre.replace('play_python 0\n', 'play_python 5\n'), ['--variant', 'libre'], 1,
                                                'libre: play_python is 5, expected 0'),
            'libre with only AndroidX': (libre.replace('androidx_dex 0\n', 'androidx_dex 2\n'), ['--variant', 'libre'], 1,
                                         'libre: androidx_dex is 2, expected 0'),
            'libre with only the glue': (libre.replace('glue_dex 0\n', 'glue_dex 1\n'), ['--variant', 'libre'], 1,
                                         'libre: glue_dex is 1, expected 0'),
        }
        got, want = {}, {}
        with tempfile.TemporaryDirectory() as tmp:
            bindir = os.path.join(tmp, 'bin')
            os.makedirs(bindir)
            with open(os.path.join(bindir, 'docker'), 'w', encoding='utf-8') as f:
                f.write('#!/bin/bash\ncase "$1" in\n    image) exit 0 ;;\n'
                        f'    run) cat "{tmp}/verify.out" ;;\n    *) exit 2 ;;\nesac\n')
            os.chmod(os.path.join(bindir, 'docker'), 0o755)
            tree = os.path.join(tmp, 'tree')
            version_tree(tree)
            po = os.path.join(tree, 'contrib', 'platurum', 'locale', 'po')
            os.makedirs(po)
            for lang in ('de_DE', 'fr_FR', 'ru_RU'):
                open(os.path.join(po, lang + '.po'), 'w').close()
            script = os.path.join(tree, 'contrib', 'platurum', 'build-release-apk.sh')
            shutil.copy(REL, script)
            subprocess.run(['git', 'init', '-q'], cwd=tree, check=True, capture_output=True, timeout=60)
            apk = os.path.join(tmp, 'apk', 'Platurum.apk')
            os.makedirs(os.path.dirname(apk))
            open(apk, 'w').close()
            for label, (output, args, rc, text) in rows.items():
                with open(os.path.join(tmp, 'verify.out'), 'w', encoding='utf-8') as f:
                    f.write(output.format(catalogs=3))
                r = subprocess.run(['bash', script, 'arm64-v8a', *args, '--verify-only', apk], capture_output=True,
                                   text=True, timeout=60, env={'PATH': bindir + os.pathsep + os.environ['PATH'], 'HOME': tmp})
                got[label] = (r.returncode, text in r.stdout + r.stderr)
                want[label] = (rc, True)
        self.assertEqual(want, got)
