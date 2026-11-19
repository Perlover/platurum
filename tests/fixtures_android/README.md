# Recorded python-for-android output (qt6 bootstrap)

`p4a_qt6_dist/` holds real files of a p4a dist directory as they are when `p4a.hook`'s `after_apk_build` runs
(after `build.py` rendered the resources and the manifest, before gradle). They feed
`tests/test_android_p4a_hook.py`.

Recorded on 2026-11-19 from a debug build of this code base with the same Docker image (p4a of
`contrib/android/Dockerfile`), dist `.buildozer_qml/android/platform/build-x86_64/dists/Electrum/`:

- `src/main/res/drawable/splash.xml`, `src/main/res/values/apptheme.xml`: byte-for-byte copies (identical to the
  bootstrap's `src/res_initial/` versions).
- `src/main/AndroidManifest.xml`: the rendered manifest, with the one change of removing the gossip services block
  that the hook had already inserted (`p4a_hook.SERVICES`, removed verbatim), i.e. the manifest as the hook gets it.
- `src/main/res/mipmap-anydpi-v26/` exists and is empty at that point (git does not keep empty directories: the test
  creates it).
