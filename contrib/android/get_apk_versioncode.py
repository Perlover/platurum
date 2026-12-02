#!/usr/bin/python3
"""Print the Android versionCode of an APK built for one ABI.

usage: get_apk_versioncode.py [--release] <android_arch>

Two schemes (Platurum, BR-20):

- without --release (test builds, `make_apk.sh ... debug`, package app.platurum.test.electrum): Electrum's scheme
  below, from ELECTRUM_VERSION, unchanged, so that the test builds already installed keep updating;

- with --release (release builds, `make_apk.sh ... release|release-unsigned`, package app.platurum.wallet): from
  PLATURUM_VERSION, which must be exactly MAJOR.MINOR.PATCH in ASCII digits without leading zeros:

      versionCode = ((MAJOR * 100 + MINOR) * 100 + PATCH) * 10 + ABI digit

  with the ABI digits of ARCH_DICT (x86_64 4, arm64-v8a 3, armeabi-v7a 2, x86 1, null 0). Refused: any other form of
  the version (no alpha/beta: Google Play and F-Droid never accept a versionCode twice), MINOR or PATCH above 99
  (0.100.0 would collide with 1.0.0), a code above Google Play's maximum 2100000000. Examples: 0.1.0 on arm64-v8a
  is 1003, 1.0.0 on arm64-v8a is 100003. The Google Play bundle (AAB, BR-182) takes the digit of null, 0, whatever
  ABIs it carries (`--release null`): 0.1.0's AAB is 1000, below the website's APK of the same version (1003, so Play
  never moves a website user sideways to the same version), and every next version's AAB (0.1.1: 1010) is above every
  code of the version before it. The two codes of one version may be released in either order (the release command,
  BR-366: each kind only grows, no code is released twice, no version below a released one). A versionCode once
  uploaded to Google Play is burnt for good: a broken upload is fixed
  by the next PATCH version, never by reusing its code. This docstring is the one place where the release scheme is
  written down.
"""

import importlib.util
import os
import re
import sys

ARCH_DICT = {
    "x86_64": "4",
    "arm64-v8a": "3",
    "armeabi-v7a": "2",
    "x86": "1",
    "null": "0",
}

# Google Play's largest allowed versionCode
MAX_VERSION_CODE = 2_100_000_000

_RELEASE_VERSION_RE = re.compile(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', re.ASCII)


def _load_version_module():
    project_root = os.path.abspath(os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
    version_file_path = os.path.join(project_root, "electrum", "version.py")
    # load version.py; needlessly complicated alternative to "imp.load_source":
    version_spec = importlib.util.spec_from_file_location('version', version_file_path)
    version_module = importlib.util.module_from_spec(version_spec)
    version_spec.loader.exec_module(version_module)
    return version_module


def get_electrum_version() -> str:
    return _load_version_module().ELECTRUM_VERSION


def get_platurum_version() -> str:
    return _load_version_module().PLATURUM_VERSION


def get_android_versioncode(*, arch_name: str) -> int:
    version_code = 0
    # add ELECTRUM_VERSION
    app_version = get_electrum_version()
    # if alpha/beta, and not stable: strip out alpha/beta part from last component.
    # NOTE: we REUSE the version_code int between alphas/betas and the final stable.
    #       This is not allowed on Google Play or F-Droid.
    #       This means we MUST NOT upload alphas/betas there.
    if any(c in app_version for c in ("a", "b")):
        c_pos = app_version.find("a")
        if c_pos == -1:
            c_pos = app_version.find("b")
        app_version = app_version[:c_pos]
    # now the app_version str must contain exactly three dot-delimited components
    app_version_components = app_version.split('.')
    assert len(app_version_components) == 3, f"version str expected to have 3 components, but got {app_version!r}"
    # convert to int
    for i in app_version_components:
        version_code *= 100
        version_code += int(i)
    # add arch
    arch_code = ARCH_DICT[arch_name]
    assert len(arch_code) == 1
    version_code *= 10
    version_code += int(arch_code)
    # compensate for legacy scheme
    # note: up until version 4.5.5, we used a different scheme for version_code.
    #       4_______________4_05_05_00
    #       ^ android arch, ^ app_version (4.5.5.0)
    # This offset ensures that all new-scheme version codes are larger than the old-scheme version codes.
    offset_due_to_legacy_scheme = 45_000_000
    version_code += offset_due_to_legacy_scheme
    return version_code


def get_release_versioncode(*, arch_name: str, version: str = None) -> int:
    """The release scheme of the module docstring; `version` defaults to PLATURUM_VERSION."""
    if version is None:
        version = get_platurum_version()
    if not isinstance(version, str):
        raise ValueError(f"release version must be a str, got {version!r}")
    m = _RELEASE_VERSION_RE.fullmatch(version)
    if m is None:
        raise ValueError(f"release version must be MAJOR.MINOR.PATCH (ASCII digits, no leading zeros), got {version!r}")
    major, minor, patch = (int(x) for x in m.groups())
    if minor > 99 or patch > 99:
        raise ValueError(f"release version {version!r}: MINOR and PATCH must be at most 99")
    if arch_name not in ARCH_DICT:
        raise ValueError(f"unknown android arch {arch_name!r}")
    version_code = ((major * 100 + minor) * 100 + patch) * 10 + int(ARCH_DICT[arch_name])
    if version_code > MAX_VERSION_CODE:
        raise ValueError(f"release version {version!r} gives versionCode {version_code} > {MAX_VERSION_CODE}")
    return version_code


def _usage():
    print(f"usage: {os.path.basename(__file__)} [--release] <android_arch>", file=sys.stderr)


if __name__ == '__main__':
    args = sys.argv[1:]
    release = False
    if args and args[0] == '--release':
        release = True
        args = args[1:]
    if len(args) != 1:
        _usage()
        sys.exit(1)
    android_arch = args[0]
    if android_arch not in ARCH_DICT:
        _usage()
        print(f"error: unknown {android_arch=}", file=sys.stderr)
        print(f"       should be one of: {list(ARCH_DICT.keys())}", file=sys.stderr)
        sys.exit(1)
    if release:
        try:
            version_code = get_release_versioncode(arch_name=android_arch)
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            sys.exit(1)
    else:
        version_code = get_android_versioncode(arch_name=android_arch)
    assert isinstance(version_code, int), f"{version_code=!r} must be an int."
    print(version_code, file=sys.stdout)
