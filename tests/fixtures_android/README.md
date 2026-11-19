# python-for-android dist directory as the hook gets it (qt6 bootstrap)

`p4a_qt6_dist/` holds the files of a p4a dist directory that `p4a.hook`'s `after_apk_build` reads, as they are when
it runs (after `build.py` rendered the resources and the manifest, before gradle). They feed
`tests/test_android_p4a_hook.py`.

Taken on 2026-11-19 from a debug build of this code base with the same Docker image (p4a of
`contrib/android/Dockerfile`), dist `.buildozer_qml/android/platform/build-x86_64/dists/Electrum/`. The hook had
already run on that dist, so two files are copies and one is derived:

- `src/main/res/drawable/splash.xml`: a byte-for-byte copy of the bootstrap's `src/res_initial/drawable/splash.xml`
  (the dist's `src/main/res/drawable/splash.xml` is the hook's output; `build.py` makes `src/main/res` a fresh copy
  of `src/res_initial` on every build).
- `src/main/res/values/apptheme.xml`: a byte-for-byte copy of the dist's file (the hook does not change it; it
  writes `values-v31/apptheme.xml` instead).
- `src/main/AndroidManifest.xml`: DERIVED, not recorded as such: the dist's manifest (the hook's output) with the
  hook's two additions removed, i.e. the `android:roundIcon` line and the gossip services block before
  `</application>`. Running the hook on it gives the dist's manifest back byte for byte.
- `src/main/res/mipmap-anydpi-v26/` is not here: in the dist it holds the hook's own `icon.xml` and
  `icon_round.xml`. When the hook runs it is empty: the bootstrap's `src/res_initial/mipmap-anydpi-v26/` is empty,
  and `build.py` writes an `icon.xml` there only when `icon.adaptive_foreground/background` are set, which the spec
  does not do. The test creates it empty (git does not keep empty directories).
