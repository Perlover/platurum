# The emulator test harness (BR-458)

One command builds the emulator test APK of a commit, raises the pinned Android emulator and a regtest stand, runs the
scenarios and writes a verdict. Every scenario is proven by its own named fault: overlaid on the installed build, the
scenario turns RED on its named check, then green again after the revert. Release builds provably carry neither the
probe nor a fault (the counters of `contrib/platurum/build-release-apk.sh`).

```
make -C contrib/platurum/emulator smoke REF=<commit> [ONLY=S1,S2]    # S1–S4; exit 0 only when all are green
make -C contrib/platurum/emulator prove REF=<commit> ONLY=<S1..S4>   # one scenario per session
make -C contrib/platurum/emulator verdict EVIDENCE=<evidence dir>    # print and validate a verdict
make -C contrib/platurum/emulator clean                              # leftovers; refused while a session runs, keeps a queued run's dir
```

Run it in the background. Each target queues itself in the project's test queue (`scripts/test-lock`) and holds the
machine's heavy-work lock only for its emulator session, at most 45 minutes: at the bound the session's whole process
group is signalled and its trap removes the containers and copies the logs before the lock is released. A stale fault (its old text not found
exactly once at REF) stops the target with `stale fault <id>` and exit 4 before any queue or emulator; a harness failure
is exit 3, a red scenario or an unproven fault exit 1.

## Layout

| path | what |
|---|---|
| `Makefile`, `entry.sh` | targets; argument checks, `heavy-lock.sh check`, the faults checked on REF, the test queue |
| `run.sh` | inside the queue: build (or reuse) the APK, compare its QML fault targets with REF, the session under the heavy lock |
| `session.sh` | one session: the emulator container, boot, logcat, the stand, the runner; a trap removes everything |
| `stand.sh`, `stand/mkgossip.py` | bitcoind + electrumx, W1 from an invented seed funded 0.025 BTC, the invented gossip db of S4 |
| `images.env` | the ONE pin of the images, by ID (the emulator image built by `make image`), the system image of each Android version a run may ask for (`API=`), and the default version |
| `emu.py`, `emutest/` | the runner (stdlib only): adb, the probe's client, faults, detectors, redaction, the verdict |
| `testkit/` | the probe; packed only by `build-test-apk.sh x86_64 --emulator` as `electrum/gui/qml/testkit/` |
| `scenarios/s1.py`…`s4.py` | one file per scenario: its checks, its named faults, its stimuli |
| `faults/<id>.json` | one fault: target, the old text (exactly once), the new text with the marker, the check it must turn red |
| `allowlist.txt` | log lines the detectors ignore, each with its reason; hashed into every proof |
| `fixtures/` | excerpts of track crash-v56-426's real logcats (S3's positive control) |

## The probe (testkit)

`install_build_extension()` (found by `electrum.gui.qml.install_build_extensions()` at app start) only registers a hook
for `init_qml`. When the app exists, the probe checks its gate, in this order, one log line per refusal: the raw config
key `platurum_testkit` is exactly `true`; Android, package `app.platurum.test.electrum`; a debuggable build. Then a 200 ms
timer serves commands written by the harness as files under `files/data/testkit/cmd/` and answers in `out/`. The commands
only read: `hello`, `tree` (visible items: class, objectName, plain text, rectangle), `taps` (presses the window got),
`loaded` (sha256 of files under the app directory, a module's loader). The probe never logs a text of the screen.

Touches are real (`adb shell input tap`) at the centre the probe reports; letters in S4 are taps on Gboard's keys.

## Faults

A product fault (`py`, `qml`) replaces its old text — exactly once in REF's file — by a new text that carries the marker
`PLATURUM-` + `FAULT <id>` (a Python marker as an assigned string constant: it must survive compilation). The harness
writes the faulted file into the installed app (`files/app/<path>`; a `.py` beside the shipped sourceless `.pyc`), wipes
the module's `__pycache__` and Qt's QML disk cache, restarts the app and requires the probe's `loaded` to show the
overlay (a Python one loaded from source). A fault that did not load is a harness error, never a survivor. The revert
writes the original bytes back (or removes the `.py`) and requires the sha256 the APK packs. A reinstall of the same APK
is not a revert: p4a re-extracts the app only when its private version changes.

A harness fault (`harness`) changes the harness's own run — a line added to the run's allowlist (S3), the order Gboard's
keys are tapped (S4).

## Scenarios

| id | named check ← its fault | stand |
|---|---|---|
| S1 boot-home | `s1.home.onchain.amount` ← `s1-balance-div10` | Ф0: expected = bitcoind's UTXO sum of W1, BR-31's format: `2 500 000` |
| S2 tap-navigation | `s2.nav.history.current` ← `s2-nav-noop` | Ф0 |
| S3 error-detectors | `s3.fixture.deaths` ← `s3-blind-death`; `s3.qml_error` ← `s3-blind-qml`; `s3.py_traceback` ← `s3-blind-py` | Ф0 + stimuli |
| S4 text-entry | `s4.search.composing` ← `s4-br53`; `s4.search.text` ← `s4-keys-rotated` | Ф0 + Ф10 gossip |

Other checks of a scenario are diagnostics, not proven. In `smoke` a scenario red on an assertion is retried once and
the retry is written into the verdict (`verdict.txt`: `retried once; first: …`); a detector hit, a missing element or a
timeout is never retried. `prove` never retries. S1 refuses (harness error) a stand whose bitcoind does not hold the
0.025 BTC stand.sh funds W1 with.

## Evidence

`<main checkout>/.apk-build/emulator-runs/<commit>-<stamp>-<target>/`: `verdict.json`, `verdict.txt`, `logcat.txt`,
the build log, and per failed check the probe's tree and a screenshot. The probe's raw replies stay in
`/dev/shm/pemu-<run>` and die with the run. Every text copied to disk — the trees, the uiautomator dumps, the verdict,
the logcat and the emulator's log (line by line) — is redacted against the run's invented seed and any run of three
BIP39 words, inside one text and across consecutive items of a tree (a seed page shows one word per item); a screen
whose text was masked, or a secure one, is not photographed. The verdict records the sha256 of the APK, the scenario and fault files, the trees of
`emutest/` and `testkit/`, `allowlist.txt`, REF and the image IDs: a change of any of them invalidates a proof.

## Measured 05.12–06.12.2026 on `ec9dd25fb` (the questions V1–V10 of the inventory, §2.10; V11, V12 added)

The emulator build of `ec9dd25fb` (`…-215157-x86_64-ec9dd25fb-emu.apk`), image `e1ea5b82a47f` (Android 14, API 34,
google_apis x86_64, pixel_6 AVD, `hw.keyboard=no`), the harness of track emu-harness (BR-458). Evidence: the verdicts in
`.apk-build/emulator-runs/ec9dd25fb-20261205-*`.

| | question | answer, measured |
|---|---|---|
| V1 | does a `.py` placed beside the shipped sourceless `.pyc` win? | yes: under the S1 fault the probe saw `electrum.gui.qml.qewallet` loaded by `SourceFileLoader` from `files/app/…/qewallet.py`; after the revert by `SourcelessFileLoader` from the `.pyc`, whose sha256 equals the packed one |
| V2 | does uiautomator see Gboard's keys? | not with a plain `uiautomator dump` (only the focused app window: 0 IME nodes); yes with `uiautomator dump --windows` (160 IME nodes, all 26 letters, Delete, Space as `content-desc`) — S4 taps keys from that dump |
| V3 | does `adb input text` scramble letters? | sometimes: into the empty search field `kestrel` arrived as `elrstke` once (BR-59's kind) and whole once (two sessions, same build family) — not deterministic either way; digits arrived whole in S4 every time. Letters in scenarios: taps on Gboard's keys; a password typed through adb is checked by the masked field's length and retyped if short |
| V4 | python3 / PIL in the emulator image? | python3 3.12 yes, PIL no: the runner is stdlib only; nothing downloaded |
| V5 | window offset and device pixel ratio | dpr 2.625; Qt reports the window at (0, 0), but a tap lands 48.8 scene px higher (the status bar): the harness calibrates once per session with a tap on an inert text in the middle of the unlock dialog (a tap above its title closes it) |
| V6 | does `dumpsys notification --noredact` give texts? | yes (`android.title=`, `android.text=` lines present) |
| V7 | boot time | cold boot (`-no-snapshot`, a fresh AVD) 40–71 s; snapshots not used |
| V8 | ARM translation in the image? | yes: `ro.product.cpu.abilist` = `x86_64,arm64-v8a`, native bridge `libndk_translation.so` |
| V9 | does the probe load with no product change? | yes, through `install_build_extensions()` and the `init_qml` hook; without the key the app logs `testkit refused: platurum_testkit is not True` and creates no probe directory |
| V10 | does p4a re-extract `private.tar` on an ordinary start? | no: an overlay survives force-stop and start (the probe's `loaded` shows it after the restart); p4a re-extracts only when the APK's private version changes, so a reinstall of the SAME APK is not a revert |
| V11 | can Qt's QML disk cache serve old code? | without the probe Qt writes 68 `.qmlc/.jsc` files under `cache/qmlcache` (the wipe removes exactly those 68); with the probe (`QML_DISABLE_DISK_CACHE=1` set after its gate) a full run leaves 0 such files anywhere in the app's data. Both stay: the probe's switch and the wipe before every start after an overlay or revert |
| V12 | does Python's bytecode cache serve an old overlay? | Python writes `__pycache__/<module>.cpython-311.pyc` beside an overlaid `.py` (the wipe on revert removed 1); it is wiped before every start after an overlay or a revert |

Sessions: smoke S1–S4 ≈ 3 min after boot; `prove` S1 7 min, S2 6 min, S3 13 min, S4 25 min (all within the 45-minute
bound).

## Image (BR-460), measured 06.12.2026 on `ab3eebf3f`

```
make -C contrib/platurum/emulator image [NOCACHE=all|sdk]     # build it; prints the image ID and whether images.env pins it
make -C contrib/platurum/emulator smoke REF=<commit> API=35    # a run on Android 15; API=34 or none: Android 14
```

`Dockerfile.emu`, its context `image/` alone (fetch.sh, unpack.sh, package-xml.sh, verify.sh): `debian:trixie-slim` by
digest, Debian's packages from one dated snapshot of snapshot.debian.org (python3 for the runner, a JRE for avdmanager,
the emulator's libraries), and five archives straight from dl.google.com, each pinned by url, size and Google's sha1
(download) and by sha256 and revision (unpack, no network) — a different archive or revision stops the build at its
step. No sdkmanager: it would resolve «latest». So `package-xml.sh` writes what sdkmanager would have written beside each
package (avdmanager knows a system image only by its `package.xml`, ABI lists included — without them it fails with a
bare `null`). The last step makes an AVD from each system image as session.sh does, as a non-root uid, with no network.
`image.sh` holds the heavy-work lock for the build and keeps the log in `<main checkout>/.apk-build/emulator-image/`.
A rebuild with the cache dropped gives the same packages but a NEW image ID (Docker records the build's times): re-pin
`EMU_IMAGE` in images.env and run `smoke` on both versions before relying on it.

| | API 34 | API 35 |
|---|---|---|
| system image | Android 14, `system-images;android-34;google_apis;x86_64` r14 (as in `electrum-android-emu:1`), build UE1A.230829.050 | Android 15, `…android-35…` r9, build AE3A.240806.043 |
| SDK beside it | emulator 37.3.10, platform-tools 37.0.3, cmdline-tools 20.0 | same |
| `smoke` S1–S4 | green (`.apk-build/emulator-runs/ab3eebf3f-20261206-035750-smoke`) | green (`…-040723-smoke`); `prove S1` proven (`…-041151-prove`) |
| cold boot (`booted in`) | 104 s; 69 s with no app (a probe session) | 69 s, 63 s; 50 s with no app |
| navigation | gestures (`navigation_mode` 2), navigation bar inset `[0,2274][1080,2400]` | gestures (`navigation_mode` 2); no `navigationBars` inset source found by the same query |
| status bar inset | `[0,0][1080,63]` | `[0,0][1080,63]` |
| V5: a tap's offset in scene px | `[0.1, -23.86]` — the window starts below the status bar | `[0.1, -0.05]` — the app is drawn edge to edge (under the status bar); the harness's calibration absorbs both |
| S4's search field (scene px) | `y` 80 | `y` 104 — the content moved down by the inset the app now applies itself |
| Gboard | 12.4.05 (preload); uiautomator `--windows` sees 160 IME nodes, all 26 letters | 14.2.09 (preload); 148 IME nodes, all 26 letters |
| notification shade | a swipe down from the top edge opens it (focus `NotificationShade`); `cmd statusbar expand-notifications` leaves the focus on the launcher | same |

Image: `sha256:2725a5ee2970…`, 9876 MB (the recipe-less `electrum-android-emu:1`: 14 GB, kept on disk). Build time: about
3½ minutes cold on this machine — downloads and apt 86 s, unpacking 77 s, the copy into the image, the check and the
export about 45 s (the steps of the first builds, 06.12); from the cache 1 s.
