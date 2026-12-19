# python-for-android dist directory as the hook gets it (qt6 bootstrap)

`p4a_qt6_dist/` holds the files of a p4a dist directory that `p4a.hook`'s `after_apk_build` reads, as they are when
it runs (after `build.py` rendered the resources and the manifest, before gradle). They feed
`tests/test_android_p4a_hook.py`.

Taken on 2026-11-19 from a debug build of this code base with the same Docker image (p4a of
`contrib/android/Dockerfile`), dist `.buildozer_qml/android/platform/build-x86_64/dists/Electrum/`. The manifest was
re-derived on 2026-12-19 (BR-640, track android-490) from the rebased p4a `7347c85b` (electrum_202701): dist
`build-arm64-v8a/dists/Electrum/` of a cold debug build of the track's tree; its qt6 template no longer writes `<uses-sdk>`
(Gradle sets the SDK levels) nor the commented-out Qt meta-data, and the permissions and the `keyauth` scheme are those of
today's spec; the hook run on it gives that dist's manifest back byte for byte. `splash.xml` and `apptheme.xml` of that
dist are byte-equal to the files below. The hook had already run on that dist, so two files are copies and one is derived:

- `src/main/res/drawable/splash.xml`: a byte-for-byte copy of the bootstrap's `src/res_initial/drawable/splash.xml`
  (the dist's `src/main/res/drawable/splash.xml` is the hook's output; `build.py` makes `src/main/res` a fresh copy
  of `src/res_initial` on every build).
- `src/main/res/values/apptheme.xml`: a byte-for-byte copy of the dist's file (the hook does not change it; it
  writes `values-v31/apptheme.xml` instead).
- `src/main/AndroidManifest.xml`: DERIVED, not recorded as such: the dist's manifest (the hook's output) with the
  hook's additions removed, i.e. the `android:roundIcon` and `android:dataExtractionRules` lines, the sticky splash
  meta-data line, and the services block and the LaunchMotion provider before `</application>`. Running the hook on it
  gives the dist's manifest back byte for byte.
- `build.gradle` (BR-640, 2026-12-19): a byte-for-byte copy of that same dist's `build.gradle` as p4a rendered it (the
  hook of that build did not touch it yet; since then it adds the `buildFeatures` block, which the rebased p4a's
  template no longer writes); its last render there was the libre variant's (no Google dependency).
- `src/main/res/mipmap-anydpi-v26/` is not here: in the dist it holds the hook's own `icon.xml` and
  `icon_round.xml`. When the hook runs it is empty: the bootstrap's `src/res_initial/mipmap-anydpi-v26/` is empty,
  and `build.py` writes an `icon.xml` there only when `icon.adaptive_foreground/background` are set, which the spec
  does not do. The test creates it empty (git does not keep empty directories).

# p4a command lines as buildozer logs them (`p4a_run_lines/`)

BR-640 (review of track android-490, PB-1): the lines `# Run ['/opt/venv/bin/python3', '-m', 'pythonforandroid.toolchain',
<command>, …]` that buildozer (`log_level = 2`) writes into a build's log, one per p4a command it runs: the `aab -h` probe,
`create` and the package command, each ending in the spec's `p4a.extra_args` (`--no-optimize-python`, `--skip-prebuilt`).
They feed `tests/test_android_toolchain.py` (TestP4aArgs) and the stand-in build.sh of `tests/test_android_release_id.py`
(`_ClonePrep`). Taken on 2026-12-19 by `grep -a -E "^# Run \[.*'pythonforandroid\.toolchain', "` from two logs of the
track's build area (image `electrum-android-builder-img-platurum-br640`, p4a `7347c85b`, commit `07a48bbb7`), unchanged:

- `test-arm64-v8a.log`: `out/build-2026-12-19-130020-arm64-v8a.log` lines 564, 700, 3361 (the test arm64-v8a play
  build of `build-test-apk.sh`: dist `Electrum`, `apk`);
- `release-arm64-v8a.log`: `release/out/build-2026-12-19-130333-arm64-v8a.log` lines 570, 706, 3371 (the release APK
  build of `build-release-apk.sh`: dist `wallet`, `apk`).

# CPython 3.14.10's thread pool (`cpython-3.14.10/thread.py`)

BR-640 (review of track android-490, I3): `Lib/concurrent/futures/thread.py` of the CPython the phone runs, a
byte-for-byte copy (274 lines, sha256 `7f95079dda8064cd372c9c0ea60c7e172b34c8f2aa0c3d9213e85b8584aa033c`) taken on
2026-12-19 from `Python-3.14.10.tgz` of the track's build cache (`packages/python3/`), whose sha512 (`78e34663…`) is the
pin of `contrib/android/p4a_recipes/python3/__init__.py`. Licensed to the PSF (its header). It feeds
`tests/qml/test_qml_close_exit.py` (`test_the_thread_pool_of_cpython_3_14`), which loads it as a module of its own and
runs `electrum.util.DaemonThreadPoolExecutor`'s code on it.
