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
