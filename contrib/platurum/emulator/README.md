# The emulator test harness (BR-458)

One command builds the emulator test APK of a commit, raises the pinned Android emulator and a regtest stand, runs the
scenarios and writes a verdict. Every scenario is proven by its own named fault: overlaid on the installed build, the
scenario turns RED on its named check, then green again after the revert. Release builds provably carry neither the
probe nor a fault (the counters of `contrib/platurum/build-release-apk.sh`).

```
make -C contrib/platurum/emulator smoke REF=<commit> [ONLY=S1,S2]    # every scenario, in the sessions of sessions.txt; exit 0 only when all are green
make -C contrib/platurum/emulator prove REF=<commit> ONLY=<S1..S41>  # one scenario per session, all its faults (never S26, S28, S29, S31, S34, S41: below)
make -C contrib/platurum/emulator prove REF=<commit> ONLY=S12:s12-no-notify   # one scenario, ONE of its faults
make -C contrib/platurum/emulator prove REF=<commit> ONLY=S28:<fault>   # BR-704: the thirteen faults of S28's row below, a session each
make -C contrib/platurum/emulator prove REF=<commit> ONLY=S29:<fault>   # BR-679: the fourteen faults of S29's row below, a session each
make -C contrib/platurum/emulator prove REF=<commit> ONLY=S31:<fault>   # BR-749: the three faults of S31's row below, a session each
make -C contrib/platurum/emulator prove REF=<commit> ONLY=S34:<fault>   # BR-767: the seven faults of S34's row below, a session each
make -C contrib/platurum/emulator prove REF=<commit> ONLY=S41:<fault>   # BR-871: the six faults of S41's row below, a session each
make -C contrib/platurum/emulator smoke REF=<commit> ONLY=S26 [PREVIOUS=<ref>]  # BR-644: S26 updates over the previous release
                                                                      # (BR-651, default: the release REF updates — the highest
                                                                      # tag v<a>.<b>.<c> below REF, a tag on REF itself not one)
                                                                      # REF with that release's app code (only the harness, tests
                                                                      # or docs since it): S26 has nothing to prove over it and is
                                                                      # refused before its session, a whole smoke stops there;
                                                                      # PREVIOUS=<an older release> runs it over an older one
make -C contrib/platurum/emulator verdict EVIDENCE=<evidence dir>    # print and validate a verdict, or a smoke's run with all its parts
python3 -I -B contrib/platurum/emulator/emu.py smoke-gate --repo . --commit <full sha> --runs <main checkout>/.apk-build/emulator-runs
                                                                      # the release command's gate (BR-534), Evidence
make -C contrib/platurum/emulator clean                              # leftovers; refused while a session runs, keeps a queued run's dir
```

Run it in the background. Each target queues itself in the project's test queue (`scripts/test-lock`) and holds the
machine's heavy-work lock only for its emulator session, at most 45 minutes: at the bound the session's whole process
group is signalled and its trap removes the containers and copies the logs before the lock is released. A stale fault (its old text not found
exactly once at REF) stops the target with `stale fault <id>` and exit 4 before any queue or emulator; a harness failure
is exit 3, a red scenario or an unproven fault exit 1. A `prove` that made no proof (a red baseline) is an error (exit 3).

**A smoke is one run of several sessions** (BR-553). `sessions.txt` divides the scenarios: one line, one session with its own
stand, its own turn in the test queue and its own 45 minutes; between two sessions the queue is free for others. Every
`scenarios/s<n>.py` stands there exactly once, in number order inside its line, else the run is refused before any queue
(exit 2): a new scenario is its file and its number there. The sessions write `part-1/`, `part-2/`, … of one evidence dir.
A session that ended red, in an error or at its bound does not stop the ones after it (one run shows everything); a cancel
does, and so does a session that never began (no APK). A session refused by the queue or the lock before it began is queued
again, three times at most; one that began is never repeated. The exit code is 3 if a session ended so, else the first
that is not 0; `smoke.txt` sums the run up with each session's minutes and names every scenario green on its second try only,
with its first red message (BR-724).

**What runs is a copy of this directory**, taken when the command starts (`emu.py snapshot`; without `__pycache__/` and
`*.pyc`): a tree edited while the run waits or runs changes nothing of it. `harness.commit` is the commit whose
`contrib/platurum/emulator` the copy equals byte for byte — the checkout's HEAD, else REF — and `<HEAD>-dirty` when it equals
neither; any other file there counts, one git ignores too, and so does a symbolic link, to a file or to a directory.
**Not refuted: the mark is set by the code it marks.** `emu.py snapshot` runs from the tree it copies, and the copy's own
code writes the verdict; a tree edited to lie about itself writes any mark and any hash it likes, and the release gate
reads that record, it does not rebuild it. No run can measure this, as none could before BR-553 (`prepare` ran from the
same tree). What holds instead: an edit by accident or forgotten is caught, the bytes being compared; a lie needs a
deliberate edit of this directory's code, a change reviewed and committed as any other.

`ONLY=S<n>:<fault id>` (BR-462) proves one fault of the scenario in its own session, for a scenario whose faults do not
fit one 45-minute session — **S26 is proven only so** (`prove ONLY=S26:<fault>`, about 27 min each; its baseline and two
runs per fault, 13 runs of about 6.5 min, are far over the bound: a whole `ONLY=S26` is killed there and writes no
verdict), and so is **S28** (BR-704, `prove ONLY=S28:<fault>`, about 15 min each, thirteen faults) and **S29** (BR-679, `prove ONLY=S29:<fault>`, fourteen faults) and **S31** (BR-749, `prove ONLY=S31:<fault>`, three faults: each run
spends one of the stand's five C channels, a whole `ONLY=S31` would need seven) and **S41** (BR-871, `prove ONLY=S41:<fault>`, six faults: each
run of it takes over six minutes): entry.sh refuses (exit 2, before any queue) an id without its `faults/<id>.json`, a fault of another scenario,
two ids, an empty id, or an id in `smoke`; the id reaches the runner as the work dir's `fault-only.txt`. **Sessions prove a scenario together only when their verdicts have the same `ref`, `apk.sha256`, every
`harness.*` hash and the same `images`** — otherwise each proves nothing for the other.

## Layout

| path | what |
|---|---|
| `Makefile`, `entry.sh` | targets; argument checks, the copy of this directory, `heavy-lock.sh check`, the faults checked on REF, the sessions one after another, each through the test queue |
| `sessions.txt` | BR-553: the division of the smoke into sessions |
| `run.sh` | inside the queue: build (or reuse) the APK, compare its QML fault targets with REF, the session under the heavy lock; BR-644: for a part whose scenario installs a previous release (run.json `previous`, from `emu.py prepare`) that release's APK found or built the same way and checked against REF's (`emu.py check-previous`) |
| `session.sh` | one session: the emulator container, boot, logcat, the stand, the runner; a trap removes everything |
| `stand.sh`, `stand/` | bitcoind + electrumx (Ф0), W1 from an invented seed funded 0.025 BTC; Ф1: peer B (REF's daemon, `lightning_listen`) and a channel W1–B of 0.02 BTC opened by a CLI daemon of W1 pushing 0.005 BTC, then handed to the app (`stand/handover.py`); the seed chosen by `stand/seedpick.py`; S4's invented gossip db (`stand/mkgossip.py`). BR-462: a 0.08 BTC top-up; Ф6: peers C1–C5, one channel each with a revoked commitment of the peer recorded (`f6.json`); the channel-backup decoder pinned to the tag `v1.0.3` (`stand/backupdecode.py`, `pemu-<run>-dec`); bitcoind's watch-only wallet `w1watch` of W1; BR-632: CLN (`pemu-<run>-cln`, the image REF pins in `contrib/platurum/regtest-mpp/images.env`, read from REF's tree), lightning on the namespace's 127.0.0.1:9750, no funds and no channel, `cln.json` (its image and port, or why it did not start: then S25 alone is a harness error); BR-679: the LNURL-pay service `stand/lnurlpay.py` (`pemu-<run>-lnurl`, the stand image, https on the namespace's 127.0.0.1:443): LUD-16 and LUD-06, a comment (LUD-12), a successAction `message` (LUD-09), its invoices from CLN, its certificate signed by a CA made for the run; `p<digits>@pemu.invalid` is honest, the invoices of `m<digits>` are for ten times the amount; every request a line of `lnurl/requests.jsonl`; `lnurl.json` (its host and port, or why it did not start: then S29 alone is a harness error); BR-871, Ф5: in a session with S41 alone B also serves swaps, Electrum's own plugin `swapserver` over HTTP on the namespace's 127.0.0.1:5455 |
| `images.env` | the ONE pin of the images, by ID (the emulator image built by `make image`), the system image of each Android version a run may ask for (`API=`), and the default version |
| `emu.py`, `emutest/` | the runner (stdlib only): adb, the probe's client, faults, detectors, redaction, the verdict; `peer.py` (B as the Lightning oracle), `android.py` (the shade and the process by `dumpsys`), `away.py` (a request made in the app, the app left); BR-462: `places.py` (the backup page, a file place through DocumentsUI, typing on Gboard), `safety.py` (the URI grants, the job host's logcat, the job's state, electrumx, the judges of S10–S12); BR-538: `places.py` also the opening window's steps (moved from S11) and a held opening, `safety.py` bitcoind's and B's reads of an opening and the judges of S13–S16; BR-553: `places.py` the state record of a place file, the Channels tab's row and a channel B opens to the app, `safety.py` the judges of S17–S20, `device.py` a reboot of the device and the app's logs by file, `peer.py` B's `open_channel`; track emu-restore: `restore.py` (Ф7: the old phone's copies, the new phone, the wizard and the seed, the restore step), `peer.py` a peer's `stop`; BR-632: `cln.py` (CLN's JSON-RPC over its unix socket `<work>/stand/cln/regtest/lightning-rpc`: the offers S25 pastes, the oracle of what CLN was paid); BR-679: `lnurlpay.py` (what the LNURL-pay service was asked, the name and the CA S29 gives the device and the app, the relay that holds a payment on its way); BR-732: `closing.py` (S30–S33: a peer silent by its daemon's `close_wallet` and back by `load_wallet`, the close window of a channel, the older wallet file put back, the request from the restore step, bitcoind's reads of a closing and their judges) |
| `emutest/update.py` | BR-644, S26: a seed of the run (stdlib: Electrum's seed version, its BIP32 seed, the master key), its addresses and coins by bitcoind (`deriveaddresses`, `scantxoutset` over `wpkh(tprv/0h/{0,1}/*)`, checked once per session against W1's first address), the uninstall and the previous release's fresh install, `adb install -r` of REF, the first start (a fault overlaid after p4a unpacked the new code), the reads of History, Channels, the requests page, Home and the place, the judges |
| `emutest/daily.py` | BR-819, BR-820, S36–S40: Home's two balances as a person reads them, a button on or off that stands still, a field emptied, the keyboard by Android's word, the rows of the Channels tab |
| `testkit/` | the probe; packed only by `build-test-apk.sh x86_64 --emulator` as `electrum/gui/qml/testkit/`. **What an edit of `testkit/*.py` costs** (BR-664; no cell freezes it since BR-679): run.sh reuses an emulator APK only when its record names this probe's digest, so every APK is built again, the previous release's for S26 too; a release of before BR-640 (v1.4.1 and older) cannot be built any more, so a run with `PREVIOUS=v1.4.0` no longer finds its ready APK. The release gate is not touched: it goes over the newest release below REF |
| `scenarios/s1.py`…`s41.py` | one file per scenario: its checks, its named faults, its stimuli; `s28.py` (BR-704) also its three readers of a connection; `s41.py` (BR-871) also the relay in front of electrumx that refuses a broadcast |
| `faults/<id>.json` | one fault: target, the old text (exactly once), the new text with the marker, the check it must turn red |
| `allowlist.txt` | log lines the detectors ignore, each with its reason; hashed into every proof |
| `fixtures/` | excerpts of track crash-v56-426's real logcats (S3's positive control); `dumpsys` excerpts and the device's `date` recorded on the emulator by track emu-money-1 (the parsers' cells); BR-462: `dumpsys activity permissions` (a persisted and a temporary grant), the job host's logcat after `run -f`, `get-job-state` (scheduled, unknown); BR-538: `dumpsys activity activities` with the chooser of «Save manually» resumed (S15); BR-553: `uiautomator`'s own FATAL EXCEPTION (logcat of 10.12.2026), the smoke verdict of the release 1.1.1 (format 1); BR-580: `ip -4 route show table all`, `ip -4 rule` and `ip -4 addr show wlan0` of a session that booted without wlan0's default route (`wifi-route-failed-before.txt`, the three outputs parted by `---RULE` and `---ADDR`), and the same session's routes after `svc wifi disable; sleep 3; svc wifi enable` (`wifi-route-after-toggle.txt`) — recorded 14.12.2026 on API 34, smoke `b40815927-20261214-021036`; BR-644: `s26-dumpsys-package-after-update.txt`, `dumpsys package` right after `adb install -r` of fa57c8f18's APK over v1.3.1's (smoke `fa57c8f18-20261217-172842`) |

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

`expect_log` (BR-553, any fault): the lines of the app's log the fault is bound to cause, as expressions ending in `$` — the
core itself logs the refusal `s19-no-allowance` provokes. The detectors pass them over in the run under this fault alone and
the proof says how many (`expected_log_lines`). `allowlist.txt` would silence them in the release's smoke too.

## Scenarios

| id | named check ← its fault | stand |
|---|---|---|
| S1 boot-home | `s1.home.onchain.amount` ← `s1-balance-div10` | Ф0: expected = bitcoind's UTXO sum of W1, BR-31's format: `2 500 000` |
| S2 tap-navigation | `s2.nav.history.current` ← `s2-nav-noop` | Ф0 |
| S3 error-detectors | `s3.fixture.deaths` ← `s3-blind-death`; `s3.qml_error` ← `s3-blind-qml`; `s3.py_traceback` ← `s3-blind-py` | Ф0 + stimuli |
| S4 text-entry | `s4.search.composing` ← `s4-br53`; `s4.search.text` ← `s4-keys-rotated` | Ф0 + Ф10 gossip |
| S5 onchain-receive-arrives | `s5.home.recent.unconfirmed` ← `s5-history-no-refresh` | Ф0: the stand pays W1 `0.00123456`; Home's newest Recent row «+123 456» within 10 s, Home untouched until the read |
| S6 onchain-send-confirmtx | `s6.chain.output_to_payee` ← `s6-finalizer-half`; `s6.outcome` ← `s6-no-green-line` (qml); `s6.no_modal` ← `s6-payment-sent-back` (qml); `s6.one_notice` ← `s6-notice-not-held` (py) (BR-665, track send-outcome) | Ф0: `bitcoin:` intent for 0.0005 to a miner address; bitcoind: one new tx paying the payee 50 000 sat; the window stays with «Transaction sent» and «Close», no «Payment sent.», no «New transaction» snackbar until 8 s after «Close» |
| S7 ln-pay-fixed-amount | `s7.b.paid` ← `s7-dopay-noop`; `s7.no_modal` ← `s7-close-app-left` | Ф1: B's request by a `lightning:` intent; B: request «Paid», B's side +50 000 (read settled); ONE press of Pay..., no popup open over the page at the press |
| S8 hold-on-create-paid-away | `s8.away.paid` ← `s8-no-hold-on-create` | Ф1: a 120 sat request made in the app, its page closed, HOME; B pays at +180 s: success, B's side −120 |
| S9 ln-received-background-notification | `s9.notif.received` ← `s9-no-bg-notify` | Ф1: a 210 sat request, HOME, B pays at +60 s; `dumpsys notification`: id 100…109 «Payment received: 210 sat» posted after the payment |
| S10 place-add-file-saf | `s10.place.persisted` ← `s10-no-persist`; `s10.file.decoded` ← `s10-backup-key-xpub` | Ф1(+Ф6): places cleared first; two files made by DocumentsUI in the device storage's Download (No, Yes); Android's grants gained exactly their URIs, persisted read+write; after `force-stop`, a start and B's payment both files rewritten (checked); each file opened by the v1.0.3 decoder with the seed's key: exactly the stand's channel ids, the xpub does not open it |
| S11 open-gate-waits-for-file | `s11.mempool.empty` ← `s11-gate-no-hold` | Ф1 + top-up: an opening of 1 000 000 sat to B succeeds with the place written (order: diagnostic); then the place files moved out, the same opening: B holds it (produced), «Cancel opening» → «Opening cancelled…»; read twice — after the cancel, and after the files are back, a restart and a backup round: W1's outpoints (w1watch) unspent, the opening's funding nowhere in bitcoind |
| S12 watch-breach-app-killed | `s12.chain.penalty` ← `s12-no-penalty`; `s12.notif.breach` ← `s12-no-notify` | Ф6: one Ci per run; `s12.job.scheduled`; the app SIGKILLed; bitcoind broadcasts Ci's revoked commitment; `run -f` of job 7615; the check ran in `:channelwatch` only (logcat); the revoked to_local spent by a confirmed transaction paying only W1 (`w1watch`); notification id 3 with the inventory's text posted after the clock |
| S13 open-blocked-until-place | `s13.blocked` ← `s13-buttons-unlocked` (qml) | Ф1 + top-up (BR-538): places cleared; the opening window with B's connect string and 1 000 000 sat typed: the badge's line is the inventory's, «Connect» and «Open Channel...» disabled (the probe's `enabled`), pressed anyway: no «Connected to», B gains nothing, W1's outpoints unspent; a file place chosen in the badge's sheet → both enabled, the opening's funding (B's new channel) in bitcoind |
| S14 open-gate-backup-failed-cancel | `s14.funds_not_moved` ← `s14-failed-place-written`, `s14-timeout-sends` | Ф1 + top-up: a written place, its file moved out, the opening held (B lists it): «Backup not saved», the inventory's line, Retry / Save manually / Cancel opening; the funding never in bitcoind while polled, 20 s at least (the gate's own timer is 15 s); «Cancel opening» → «Opening cancelled…»; W1's outpoints unspent (`gettxout`), B's channel not OPEN |
| S15 open-gate-save-manually | `s15.no_keeps_held` ← `s15-no-sends` | Ф1 + top-up: S14's held opening → «Save manually» → the system chooser resumed (`dumpsys activity activities`) → BACK → «Did you send the backup?» → No: the three buttons back, nothing in bitcoind, outpoints unspent → again → «Yes, open the channel»: the funding in bitcoind |
| S16 open-gate-held-after-restart | `s16.row_after_restart` ← `s16-scan-skips-marked`, `s16-restart-cancel-sends` (the track's own) | Ф1 + top-up: S14's held opening → `am force-stop` + start (files still out): the row «The channel with … is waiting for its backup» with «Cancel opening» → the row gone; the funding nowhere, outpoints unspent (the tab's dot: a diagnostic, G6; a failed end of the opening: the detector `error`) |
| S17 state-written-after-payment | `s17.state.front` ← `s17-first-states`; `s17.state.away` ← `s17-away-no-round` (the track's own) | Ф1 (BR-553): a written place; B pays a request, the app in front, then another, the app left (read before it is opened again): the state record of the stand's channel in the file (the v1.0.3 decoder) is B's `remote_ctn`, grown, `clean` |
| S18 place-persist-after-reboot | `s18.after_reboot` ← `s18-no-persist` | Ф1: a new file place, 20 s, `adb reboot`: Android's persisted read+write grant of its document, read before any start of the app; after B's payment the file rewritten, its record B's ctn; no «No access to the backup place» |
| S19 incoming-allowed-after-connect | `s19.incoming` ← `s19-no-allowance` | Ф1 + coins for B: Connect to B, HOME; once Android resumed another package's activity, and 1 s more, B opens a channel of 0.02 BTC: before the return the notification id 1 «… The channel backup is updated.» and the channel in the place file; after it one new channel of B, OPEN |
| S20 incoming-unprotected | `s20.honest` ← `s20-says-saved` | S19 with the place's file moved out of Download (to the shell's `/data/local/tmp`, out of the app's reach): «… Its backup is not saved yet: open the wallet.»; the channel in no file of Download, each read by the decoder (none is there unless the app made or brought one back); the tab's row «The channel from … is not protected yet» with «Save manually» |
| S21 restore-step-first-run | `s21.step` ← `s21-no-pending`; `s21.later` ← `s21-later-keeps` (the track's own) | Ф7: the new phone restored from W1's seed; the restore page «Get your Lightning funds back» with its three source rows and «You can come back to this in Settings → “Channel backup”.»; «Later», then a round of the tabs: gone; the second start (unlock to Home or the page): Home, and after a round of the tabs no page |
| S22 restore-justice-old-state | `s22.chain.justice` ← `s22-no-justice` | Ф6 + Ф7: the new phone imports copy B through DocumentsUI (its read grant persisted); one Ci per run; bitcoind broadcasts Ci's revoked commitment, one block; the revoked to_local spent by a confirmed transaction paying only W1 (`w1watch`) |
| S23 restore-close-now-from-state | `s23.chain.close` ← `s23-old-ctn`; `s23.ack` ← `s23-ack-free` (qml) | Ф6 + Ф7: copies A then B imported; one Ci per run, its `remote_ctn` and balance read, then stopped by RPC (RPC and port refuse); the channel page by Ci's node id and its funding outpoint; «Close now from the saved state» → «Close from the copy» disabled until the acknowledgement → the password; the funding spent by the commitment of copy B's record (its txid by the pinned decoder; its ctn = Ci's remote ctn); after the record's `remote_delay` blocks our to_local swept to W1 |
| S24 amount-btc-gboard | `s24.after_next` ← `s24-no-conversion` (qml); `s24.request.amount` ← `s24-fraction-as-sat` (py) (BR-618) | Ф1: app en_UK, unit sat; Receive → «0.0005» tapped on Gboard's keys → the badge «= 50 000 sat» (diagnostic) → Gboard's action key «Next»: right after it the field «50 000», no badge → Lightning → the bolt11 starts «lnbcrt500u1» (else red, unpaid), B pays it, B's side −50 000 (50 000 a run: B's side holds four of prove's payments); R7 (diagnostic, once): the device's locale ru-RU (adb root, setprop, reboot; the app's config language en_UK) — the same typing and «Следующая клавиша» |
| S25 bolt12-offer-pay | `s25.window` ← `s25-no-offer-page` (qml); `s25.outcome` ← `s25-outcome-silent` (py); `s25.one-notice` ← `s25-snackbar-on-page` (qml, BR-656, track pay-notice); `s25.cln.received` ← `s25-total-plus-sat` (py, the track's own); `s25.bip21` ← `s25-bip21-amount-sign` (qml) (BR-632) | Ф1 + CLN, its own session: once per session C1–C5 stopped (each tried first eats 10 s of an invoice request's 60), a file place if none, the app's channel of 400 000 sat to CLN opened in its own window and mined until CLN says CHANNELD_NORMAL; a CLN offer of 10 000 sat typed into Send's Recipient field, select-all and copy by keys, the field emptied, «Paste»: the offer window (`offerPay`) with «Pay...» enabled, «10 000 sat», the run's description; «Pay...» → «Pay lightning invoice?» Yes → «Payment succeeded» (BR-655) and «Done», no dialog; for 3 s no «Payment succeeded» outside the page's status (no snackbar, BR-656), nothing over «Done», which closes the page at once; CLN: exactly one invoice of the offer paid, 10 000 000 msat received; then `bitcoin:?amount=0.000025&lno=<CLN's offer without amount>` by an intent: the field «2500» (sat, digits), «Pay...» enabled |
| S26 update-over-previous-release | `s26.opens` ← `s26-fresh-install` (harness, the track's own); `s26.history` ← `s26-history-empty` (py); `s26.channel` ← `s26-channels-lost` (py); `s26.request` ← `s26-requests-dropped` (py); `s26.balance` ← `s26-balance-zero` (py); `s26.backup` ← `s26-place-forgotten` (py) (BR-644) | Ф1, its own session (F7): every run uninstalls the app and installs the previous release (BR-651: the release REF updates, the highest tag v<a>.<b>.<c> below REF; `PREVIOUS=` overrides for a run of its own) fresh; its wizard restores W2, a seed drawn for the run; the stand pays W2 1 000 000 sat, a file place, a channel of 400 000 sat to B from the app's window, W2 pays B 150 000, B pays W2 40 000, a request of 7 777 left unpaid — all read on the old build against the hand values (a premise); `adb install -r` of REF; Android: REF's versionName, the same first install time; the wallet opens with its password; the History «+1 000 000», «−fee» (the opening: its fee alone, the coins stay the person's in the channel; the fee by bitcoind), «−150 000», «+40 000»; one channel «Open» «400 000» and W2 pays B 60 000 over it (B: Paid, +60 000); the request of «7 777» listed once and still «Expires in …» (the page lists an expired one too), the list as before; Home's on-chain 600 000 − fee (bitcoind's UTXO set of W2 says the same); the place's row as before — ticked, the file's name, and its second line without the write status: the person's answer whether another app copies the file — and its file rewritten after the payment |
| S27 label-kept | `s27.leave` ← `s27-no-leave-writer` (py); `s27.label` ← `s27-no-write` (py); `s27.typed` ← `s27-no-left-signal` (py); `s27.send` ← `s27-no-send-label` (py); `s27.bump` ← `s27-no-carry` (py) (BR-654 + BR-657, track labels); `s27.amount_label` ← `s27-no-page-label` (qml) (BR-669, track send-outcome) | Ф0, its own session (each fault proven alone: `prove ONLY=S27:<fault>`): «Use multiple change addresses» flipped in ConfirmTx (in memory only), no `saved` line for 6 s, HOME, a `saved` line, force-stop, open: the option kept; a History row's label by ✓, then force-stop with the app in front: the label there; another label typed, no ✓, HOME, force-stop: there; a `bitcoin:…&label=` payment with the run's label typed in ConfirmTx's field (prefilled by the URI's label: a diagnostic), force-stop: the row labelled; «Bump fee...» of it: the row with the label is bitcoind's replacing txid; a `bitcoin:` payment with no amount, the label typed on the amount screen, force-stop: the row labelled. Labels per run (a nonce). Diagnostics: ✓→`saved`, HOME→`saved` (ms) |
| S28 settings-damaged | `s28.message` ← `s28-reader-throws` (py: the reader throws again, as in 1.4.5); `s28.back` ← `s28-back-closes` (qml); `s28.outside` ← `s28-tap-closes` (qml); `s28.told_again` ← `s28-told-once` (py); `s28.app_quiet` ← `s28-app-connects` (qml), `s28-rates-asked` (py, BR-711); `s28.job_quiet` ← `s28-job-connects` (py); `s28.job_kept` ← `s28-job-cancelled` (py, BR-711); `s28.job_back` ← `s28-job-not-back` (py, BR-712); `s28.copy` ← `s28-copy-emptied` (py); `s28.list` ← `s28-wizard-over-wallet` (qml); `s28.balance` ← `s28-balance-zero` (py); `s28.channels` ← `s28-channels-closed` (py) (BR-694, scenario BR-704) | Ф0, its own session (each fault proven alone: `prove ONLY=S28:<fault>`). W1 with the stand's six channels, Back tried over Home (it opens «Close Platurum?», a second one closes it: else `s28.back` is not claimed), the app SIGKILLed, `config` cut to its first half, job 7615 forced; the app started: the message, Back twice, a tap above and below; SIGKILL, the job, the start: the message again; Ok, the terms, the server typed: the list with W1 alone, the same amounts and channel rows, the cut bytes in `config.damaged.1`. Job 7615 stays scheduled at both messages and between them. Last, `config` cut once more and `am force-stop`, which takes the job away: `unknown`; the message, Ok, the terms: the job `waiting` in the same session (BR-712). **«No connection»** has three readers — the core's log, the device's table of sockets by the app's uid, a listener in the place of the chain's default server — and each must SEE the app's and the job's connection after the answer in the same run, else the check is red (`missing`); so is a window whose log is empty or whose table was read less than once a second. The second window ends right before the press that answers. A request **by name** (the exchange rates) dies at the name here, the container having no network: it is read by the line the core logs before it (`getting fx quotes for`, `requesting fx history for`), none before the answer and, as the control, the app's own after it (BR-711). INJECTED: `s28-chain-by-build` (every run, no fault) hands the chain over as an option of the start, as the release's build does: without it a regtest app whose `config` is lost comes up on mainnet. SIGKILL, not `am force-stop`, before the quiet runs: a force-stop cancels Android's jobs, so after it there is no check to be quiet (before BR-712 the job came back at the app's next start only: smoke `9f799c7e9-20261223-032508`). Not covered: a real loss of power (the file is cut by the harness); any other request by host name (its own line in the log would have to be added to `NAMES`; a bare DNS question has none), the job asking for rates (its log is read for the line too, without a control: it asks for none), UDP and the gossip job 7614; connections shorter than the sampling of the table of sockets (about three a second: the log and the listener see those); the message NOT coming again after the answer. No fault reddens: the second Back, the tap below, the job leaving the cut file alone, the copy being the only one. One red of `s28.app_quiet`, `s28.job_quiet` or `s28.copy` is the defect: `smoke` does not try again (`NO_RETRY`). Diagnostics: the bytes and sha256 of `config`, the reminder, the job's state, the ERROR line, the seconds |
| S29 lnurl-pay | `s29.button_free` ← `s29-notice-over-button` (qml, BR-715); `s29.page` ← `s29-text-lost` (py); `s29.paying` ← `s29-early-outcome` (py); `s29.same_page` ← `s29-page-replaced` (qml); `s29.outcome` ← `s29-outcome-silent` (py, the track's own); `s29.reply` ← `s29-reply-lost` (py); `s29.once` ← `s29-snackbar-too` (qml), `s29-done-elsewhere` (qml, BR-717); `s29.service.amount` ← `s29-amount-lost` (py); `s29.service.comment` ← `s29-comment-lost` (py); `s29.cln.received` ← `s29-asks-plus-sat` (py, the track's own); `s29.history` ← `s29-label-lost` (py); `s29.refused` ← `s29-refusal-silent` (py); `s29.refused.unpaid` ← `s29-invoice-trusted` (py: both guards of the amount blinded. One removed alone leaves the page as it is, the other refuses in the same words since BR-716: without the one in `payment_identifier.py` S29 loses only the diagnostic `s29.error_line`, without the one in `qelnurlpay.py` it sees nothing, the desktop cell `test_an_invoice_of_another_amount` does) (BR-676, BR-696, scenario BR-679) | Ф1 + CLN + the LNURL-pay service, its own session (each fault proven alone: `prove ONLY=S29:<fault>`); once per session a file place and the app's channel of 400 000 sat to CLN, opened in its own window through the runner's relay (`10.0.2.2:9751`). A Lightning address `p<nonce>@pemu.invalid` typed into Send's Recipient; the stand pays W1 0.0001 BTC on-chain, and as soon as the app's notice «New transaction: received …» is wholly shown «Next» is pressed: neither its words nor its surface over the button; one page with the address, the host, the service's text; 12 345 sat and a message with spaces typed; the relay held; «Pay...» → Yes → «Requesting an invoice…», «Paying…» and, while CLN is unpaid, no outcome; the relay released: «Payment succeeded», «Message from pemu.invalid» with the service's words, «Done», no second notice, «Done» leads to the wallet's root page; the service was asked once for 12 345 000 msat with the message; CLN holds one invoice, paid, 12 345 000 msat; History has one row labelled with the message, «-12 345». Then an LNURL code of `m<nonce>` by a `lightning:lnurl1…` intent, 1 500 sat: the invoice is for 15 000 sat, the page says «The recipient's invoice did not pass the checks, so nothing was paid.» (BR-716), «Pay...» is enabled, CLN's invoice stays unpaid. INJECTED: `s29-stand-ca` (every run, no fault): the run's CA at the end of the app's `certifi/cacert.pem` and pemu.invalid in the device's hosts file (a bind mount by the image's `su`), both taken back at the end, whatever became of the run; what is not back is a harness error (BR-717). **What S29 does not see:** whether the app checks certificates at all (the service's is a good one: an app that takes any is green here), whether the shipped list of CAs opens the real services, DNS, a `.onion` service, a proxy; the address by an intent and the code through Send (past the parser both are one path); letters of a message (digits and spaces only: BR-59) and its limit; a fixed amount; a successAction `url` or `aes`; a service that answers with an error, late or never; the page left while it pays; a second press; a route of more than one hop, its fee; a notice while «Pay...» is pressed (the run asks for one at «Next» only) or beside a button of another page (the desktop walk `tests/qml/test_qml_notice_place.py` goes through them), with the keyboard open, or of more than one line; the opening of the channel told once (25 s without a notice are waited for after it: `quiet_notices`); the service's text as a row of its own on the payment's page (BR-696), the amount above «Pay...» (BR-680), the green of the outcome, a notice later than 3 s after it, the amount kept after the refusal; an outcome told between CLN's holding of the payment and its preimage (the relay stops both ways). No fault reddens: the address and the host on the page, «Pay...» enabled after the refusal. How often a button was looked at, the seconds it was covered and by what stand in the verdict under `s29.button_free`. A red check, `s29.refused.unpaid` above all, that a second try turned green is still a finding: read `retried` in `verdict.txt` before a release. The refusal makes the core log one ERROR line: expected, counted (`s29.error_line`). Diagnostics: that count, the seconds, the retypes |
| S30 close-cooperative | `s30.chain.close` ← `s30-force-instead` (py) (BR-732) | Ф6: one Ci per run; Channels → Ci's row → its page (the funding outpoint) → «Close channel» → «Cooperative close» → «Close Lightning channel?» Yes; bitcoind: the funding spent by a confirmed transaction of exactly two key-hash outputs, locktime 0 — Ci's balance to a script that is not W1's, W1's balance less the fee to W1 (`w1watch`), the fee not above the one of the commitment Ci held. **What S30 does not see:** the password (off by default), a close Ci refuses or leaves in the middle, a channel with a payment in flight; «Channel closed» is a diagnostic: the page says it of any way that did not fail, under the fault too |
| S31 behind-no-local-force-close | `s31.no_local` ← `s31-mark-not-read` (py); `s31.place` ← `s31-stale-as-clean` (py); `s31.returned` ← `s31-no-sweep` (py) (BR-328, BR-329, BR-334, scenario BR-732, BR-749; each fault proven alone: `prove ONLY=S31:<fault>`) | Ф6: one Ci per run; the wallet file kept aside, two payments of Ci (its ctn 3 → 7, the place file at 7), Ci silent, the older file put back, a start; the Channels tab's row «… holds a newer state of the channel with … Do not force-close the channel from this phone: ask the node to close it.»; in the close window «Local Force-close» is there, off, and not chosen after a finger on it (a row that takes it is gone through to the end, so that the fault shows its price: the revoked commitment in bitcoind); the funding unspent then, and never spent by that commitment by the end of the run; a file place added now holds the channel `stale` at ctn 3 and every other open channel `clean` (the v1.0.3 decoder). Then «Request Force-close» → Yes, the app stopped, Ci awake alone: it closes by force itself and is silent again, a block, the app started; bitcoind: the funding spent by Ci's own commitment (its txid read from Ci before), the wallet's output of it by a confirmed transaction paying only W1, its fee not above the commitment's (BR-329, BR-749). One red `s31.no_local` is final (`NO_RETRY`), and a loss bitcoind shows is the run's outcome even when a later step of the stand fails (`s31.stand` says which). **What S31 does not see: the request reaching the node** — when both come back it is a race whose channel_reestablish is first, and after the node's proof the request waits for a new connection (BR-737); no named check stands on it until that is cured. Nor: the core's own refusal behind the row that is off (nothing reaches it), nor that the finger landed in the row (under the fault it is chosen before the press already); the card alone (no fault reddens it — the desktop cell does), a wallet behind by one state, a place in the cloud, the same wallet on two phones. |
| S32 close-local-force | `s32.saved_first` ← `s32-window-skipped` (qml); `s32.swept` ← `s32-no-sweep` (py) (BR-732) | Ф6: one Ci per run, silent; «Local Force-close» → «Close channel» → «Save channel backup and force close» with its QR code, no question and nothing in bitcoind while it stands; Back → «Close Lightning channel?» Yes → the funding spent by the wallet's own commitment (its txid from the place file's record, the v1.0.3 decoder); after the 1008 blocks of its delay the to_local spent by a confirmed transaction paying only W1, its fee not above the commitment's (BR-749). A question that never comes is a red `s32.saved_first`. **What S32 does not see:** what the QR code holds, «Copy» and «Share» of that window, a payment in flight, a sweep of an app that was closed meanwhile, a peer that answers |
| S33 restore-file-request-close | `s33.closed` ← `s33-nobody-asked` (py); `s33.swept` ← `s33-no-sweep` (py) (BR-259, scenario BR-732) | Ф6 + Ф7: the new phone from the seed, one live node (the first Ci left), B and the other Ci silent; on the restore step «Open a backup file» → DocumentsUI → copy B → «Close N channels and get the funds back…» → «Request closing» → the sheet of each silent node answered «Later»; bitcoind: the live node's funding spent by that node's own commitment (its txid read from it before), the silent ones' unspent at the end, one sheet for each silent node; the wallet's output of that commitment spent by a confirmed transaction paying only W1, its fee not above the commitment's (BR-749). **What S33 does not see:** a node that answers and does not close, two channels with one node, a file of another seed or a damaged one, «Wait one day» / «Wait 7 days» / «Close now» of the sheet (S23 closes from the channel's page), a pasted string, a QR code, the cloud, a second sheet of a node that follows the first at once, with no moment between them (it is taken for a tap that was lost) |
| S34 share-log | `s34.collecting` ← `s34-button-on`, `s34-full-button-on` (qml); `s34.shared` (no fault of its own); `s34.cancelled` ← `s34-cancel-keeps-file` (py); `s34.alive` ← `s34-window-slot` (py: the crash of 1.4.9, BR-755, the garbage collector made to come often; H6 below); `s34.replaced` ← `s34-shares-downloads` (py: «Share» gives the file in Download itself, as up to 1.4.10); `s34.access` (no fault: they are Python and QML, the rule is Java and the manifest); `s34.slow` ← `s34-copy-gone-early` (py); `s34.killed` ← `s34-piece-in-view` (py) (BR-733, scenario BR-747; BR-767, BR-743) | Ф0, its own session; its faults a session each. INJECTED: three files of 8 MB of an invented log beside the app's own, so that the app reads its full 20 MB and a press lands inside the work; removed at the end; the switch «Write a log file…» turned on in Settings. For «Share log file», then for «Share full log file»: the consent, «Collecting the log...», «Cancel» → the window gone, after the work has ended no «Share», no new file in Download and no copy to share in the wallet's own storage; the consent again → the window stays, its button off with those words at every look while the work lasts → the system chooser resumed → BACK → the window closed, one new file `platurum-log-*.txt` / `platurum-full-log-*.txt` with the line of the version Android names, the same bytes on the disk (`su`) and through Android's list of Downloads (`content read`), the full one holding the last 16 MB of the invented log unbroken. After each «Share» the harness plays the app that was given the file, a file manager told to «Replace» in the same Download: the address is the one Android lists a grant of while the chooser is open; the file in Download is deleted, then what is read at the address is put there under the same name: every byte is back, and the address tells the file's name and size. The address is refused to the shell's uid by Android, and to root, which needs no grant, by the wallet's own class wherever it is not the copy's. Then «Cancel» pressed by a loop on the device the moment the full log's file appears in Download (under its hidden name), twice at most: it must go (whether the press landed in time is luck: the diagnostic `s34.write_cancelled`). One process id from before the first tap to 15 s after the last. After that a slow receiver: Nearby Share picked in the chooser, Home, and, once Android says that the wallet is off the screen, its own process killed: the copy is whole at its address; then `:sharedfile`, the process that reads the copies out, killed too: it comes up by itself and the copy is whole again; the wallet is started for neither. The same process of the picked app lives on and holds the grant: judged when there is that app; without it the diagnostic `s34.target` says «not measured» and why, and nothing is red for it. Then the wallet stopped by a loop on the device at the sight of the full log's file in Download, once there is something in it, and killed while its name is hidden: no app is told of it, and the next start of the wallet removes it (a stop that came after the end is tried again, twice at most, then a harness error). The work is seen from outside: of the app's threads (`/proc/<pid>/task/*/stat`, about ten reads a second) the one born after the consent that used the processor most; a «Cancel» pressed when it was not alive is a harness error, never green. One red of `s34.replaced`, `s34.access`, `s34.cancelled`, `s34.alive` or `s34.killed` is the defect: no second try (`NO_RETRY`). **What S34 does not see:** a thread that ends attached to the Java VM, while the app lives through it (H5), what the anonymised log hides (the desktop cells), what the picked app itself reads (root reads at its address), an app that reads only after its own window has closed (a file manager that copies in the background: its grant ends with the window; the owner tries one on a phone), the death of `:sharedfile` by a force-stop, an update or a swipe of the wallet out of Recents while an app reads (the force-stop: K4 below; the swipe was not measured), Android 10 to 13 (on 10 a file that is not whole lies under its ordinary name, from memory), the package of the channel backup (the same functions; the desktop cells), a cancel by Back or by a tap outside, Android below 10 (no file there), a phone short of memory or of space |
| S35 hold-outgoing-settles-away | `s35.outcome_away` ← `s35-no-hold` (py); `s35.next_path` red under it too; `s35.paid`, `s35.process`, `s35.connection`, `s35.notice`, `s35.page` (no fault of their own: the judges' cells) (BR-150, scenario BR-738) | Ф1 + Ф6, its own session. B's hold invoice of 40 000 sat by a `lightning:` intent, «Pay...», Yes, and within 5 s Android's Settings in front of the app, then two apps more (an app left last is not frozen for a minute: P3); a look every 3 s at the process (`dumpsys`: frozen, the pid), the notification id 2, the app's TCP sockets to B's Lightning port (`/proc/net/tcp`: the same local address and inode in every look while the payment is on its way is one connection), what stands in front; 60 s later B is given the preimage: before the return B's side +40 000 with nothing in flight (only the wallet's own signature brings B's channel to that), «Sending a payment» gone; after it «Paid!», «Done», Home's Lightning balance −40 000 (a direct channel, no fee). **The second pass:** C1's channel with the app closed by agreement, C2 and C3 forward and open a channel to C1 each through a relay of the runner; both relays held, the payment of 10 000 sat to C1 waits 25 s at the one the wallet drew, the person away; C1 refuses it there (`test_fail_malformed_htlc`); C1 must hold it by the other node before the return: read of the nodes — the first earned nothing, the second the fee, C1 has 10 000 once, Home −10 001.01. One red of `s35.paid` or `s35.process` is final (`NO_RETRY`). **What S35 does not see:** an Android newer than the run's (the rules of freezing move with the versions; the default is Android 14), the battery setting «Restricted» (Android freezes the app whatever it does), a payment longer on its way than the minute here (the hold's bound is ten minutes; the desktop cells see its last phase), a screen turned off, a maker's own rules |
| S36 quit-after-payment | `s36.record` ← `s36-quit-hands-out-nothing` (py); `s36.log` (red under it too); `s36.gone`, `s36.record2`, `s36.gone2` (no fault of their own: the judges' cells) (BR-794, scenario BR-819) | Ф1: a written file place at B's ctn; a 300 sat request, Home, Back → «Close Platurum?»; B pays; the Yes comes 3 s after the channel's last change (the app's last `sending revoke_and_ack`, on the device's clock), between the 2 s before which no round has seen the calm and the 5 s after which the calm writes the record by itself. The file, read last before the Yes, must still hold the older record, and afterwards the app's log must say that the quit began 2.3 to 4.5 s after the change with no round of the calm before it: anything else is a harness error, never a green and never a red. The process gone within 20 s, then the file holds (B's `remote_ctn`, `clean`) by the v1.0.3 decoder, the log «the quit: 1 wallets had something to hand out, 0 not done». The app started, a second pass with the Yes 6.5 s after the change: the calm has written the record (required), the quit leaves the file as it is; that pass says nothing of what a quit writes. It needs BR-821: before it every quit logged «Event loop is closed» and the detectors turned the scenario red. **What S36 does not see:** a quit before any round saw the calm (2 s after the last change), a slow or failing place, the app swept out of Recents |
| S37 request-create-paid | `s37.page` ← `s37-page-stays` (qml); `s37.home` ← `s37-home-stale` (qml, the track's own); `s37.b` (no fault: the judge's cells) (BR-820) | Ф1: Receive → 10000 → Lightning, the page left open and untouched; B pays: within 30 s the page is the payment's — «Amount received», «10 000», no QR; one Back, Home's Lightning balance +10 000, B's side −10 000. **What S37 does not see:** another app in front (S9), an on-chain request; the inventory's second fault of this row, `createRequest(lightning=False)`, was not taken |
| S38 pay-no-amount-typed | `s38.pay_off` ← `s38-empty-is-one` (qml, the track's own); `s38.pay_on` ← `s38-amount-kept` (qml); `s38.b.paid` ← `s38-one-sat-more` (py, the track's own) (BR-820) | Ф1: B's invoice without an amount by a `lightning:` intent: «Pay...» off and a finger on it opens nothing; 30000 typed: on; pressed once, Yes: B's request «Paid», one entry of B's Lightning history under its hash, 30 000 000 msat, B's side +30 000. **What S38 does not see:** «Max», the fiat field, an amount above «Can send», a second try (BR-389) |
| S39 open-wallet-password | `s39.refused` ← `s39-error-silent`, `s39-press-lost` (qml); `s39.opens` ← `s39-old-text-again` (qml, the track's own) (BR-820) | W1's own encryption: a start, «Open Wallet», six wrong digits, the keyboard up (`dumpsys input_method`), one press of «Unlock» as long as a person's (400 ms: under a tap of no length the button of BR-427 has no time to move away): «Invalid Password», the dialog still there, no Home; the right digits in the same dialog, the keyboard up, one press: Home. **What S39 does not see:** biometrics, several wallets with other passwords, letters (BR-59) |
| S40 process-death-restore | `s40.as_before` ← `s40-channel-forgotten` (py, laid over the running app: only the process that comes back runs it); `s40.paid` (no fault: the judge's cells) (BR-820) | Ф1 + Ф6: all six channels «Open» (waited for, else a harness error); Home's two balances, the six rows of the Channels tab, B's channel read; HOME, no hold, `am kill` until the process is gone (Android's saved state stays, unlike a force-stop); Recents, the app's card tapped: another pid; the password; the same reads within 90 s; then a request of 700 sat paid by B. **What S40 does not see:** a page or a typed text open at the death, a payment on its way |
| S41 swap-window | `s41.refused` ← `s41-success-though-refused` (py); `s41.held_open` ← `s41-back-closes` (qml); `s41.again` ← `s41-never-again` (py); `s41.silent` ← `s41-sent-after-cancel` (py); `s41.arrived` ← `s41-receive-without-server-fee` (py; `s41.window` is red under it too); `s41.reverse` ← `s41-claim-fee-too-low` (py); `s41.back`, `s41.sent`, `s41.arrived2`, `s41.refused2`, `s41.cancelled`, `s41.returned`, `s41.log`, `s41.qml` (no fault of their own: the judges' cells) (BR-836, scenario BR-871; each fault proven alone: `prove ONLY=S41:<fault>`) | Ф1 + Ф5, its own session: B serves swaps, the app's Electrum server is a relay of the runner in front of electrumx; while it refuses, a broadcast is answered with electrumx's own error and goes no further, everything else passes. Channels → Swap: the four rows by the provider's terms (`/getpairs`, the arithmetic by hand), Back by the key and by the gesture closes the ready window. About 120 000 sat to Lightning, Ok → Yes → «Success!»: one transaction in the mempool that pays «You send»; after blocks B's side less by «You receive», W1's coins by «You send» and «Mining fee», Home so too. The same, refused: the note, no «Success!», Cancel alone; Back three times changes nothing; a block: the same bytes once more, refused; 45 s behind Home with a block (diagnostic `s41.away`); the refusal lifted, a block: the same transaction, «Success!», the money. Refused again, Cancel: the window says how it ended; two blocks with a network that takes everything: nothing is sent; Back closes it; at the swap's locktime the held payment goes back to B, the channel is open. About 400 000 sat to on-chain: «Success!», W1's coins more by «You receive» and what the claim did not spend of «Mining fee», never by less than «You receive». Under a fault the run ends at the red of that fault's check, and what hangs is brought to an end (blocks, at most up to the locktime) before the run after the revert. Every check but the diagnostics is in `NO_RETRY`. Both notes are held word for word, in English, at a text size of 100 %: new words of them turn it red. **What S41 does not see:** not measured are what the window does when the app is away longer than the step takes, and a provider found through Nostr; a first press of Ok that the app loses is pressed once more and noted (`s41_ok_pressed_again` of the verdict's measurements), not red |

**Of the inventory's rows, taken otherwise or not on the device** (the rest of track emu-sessions' table is in its plan):

| row | what | how |
|---|---|---|
| 523 incoming-allowed-after-connect | a channel only from the node the person pressed Connect on; one channel per allowance | not measured on the device: S19 has one node, B, and opens one channel (a core fault «accept without an allowance» leaves S19 green). The desktop cells hold both: `tests/test_lnwallet.py` К1 `test_incoming_channel_only_from_the_allowed_node_and_own_channels_stay_recoverable`, К2 `test_a_late_refusal_keeps_the_allowance_and_one_channel_spends_it` |
| 529 place-persist-after-reboot | the half «after a force-stop» | not taken by S18: `s10.file.rewritten` holds it, red under `s10-no-persist` (`222590f0e-20261212-003855-prove`) |

Other checks of a scenario are diagnostics, not proven. In `smoke` a scenario red on an assertion is retried once and
the retry is written into the verdict (`verdict.txt`: `retried once; first: …`) and said by `smoke-result` and the release
gate (BR-724); a detector hit, a missing element or a
timeout is never retried, nor a check its scenario names in `NO_RETRY` (BR-711: one red of it is the defect). `prove` never
retries. What a scenario judged before a harness error stays in the verdict when it hands its checks over with the error (S28,
S29): the scenario's `checks` of a smoke and `checks_before_error` of the measurements; the status stays `error`, exit 3. Not so when S28 fails on its WAY OUT (closing the readers, `as_before`):
the reds are lost from the verdict then, so after an `error` of S28 look for `NN-s28-*` files beside it (BR-723). S29 leaves behind a channel to
CLN, up to two unconfirmed receipts and its log allowance: nothing may run after it in one session. S1 refuses (harness error) a stand whose bitcoind does not hold for W1
the stand's floor (0.025 BTC funded, less the 0.02 BTC channel and the funding transaction's fee read from bitcoind).
S30–S33 spend one of C1–C5 a run: five runs a session, retries included, so S30–S32 leave two of their session's five and a
`prove` with two faults takes all five (S31 has three: one fault a session). S32 mines a channel's delay (1008 blocks) and stands last. After S31 the wallet's first
place stays stopped (it is ahead of the wallet): the next scenario that needs one removes the places and makes its own.
S7–S9 start with a live gate (B sees the app's W1 and the channel's peer is GOOD within 90 s, else a harness error);
B's balance is read only settled (no HTLC in flight and two reads 2 s apart with the same ctns); B's ctns never go back.
B never pays with money in another channel with W1 (a harness error): its payment would go over the fuller channel and the
stand's would look settled for nothing — so S19 and S20, which leave B such a channel, stand last in their session.

**The detectors** read the logcat and the app's log files over the scenario's window: of every process the app had in it,
by the files' names (BR-553; before, the first and the last process only). A `FATAL EXCEPTION` counts for the app's
processes — the package and `<package>:<name>` — by the `Process:` line Android writes after it; one with only `PID:` is
no app's (`uiautomator`, G8), one with neither counts (BR-545). BR-640 (D10) adds two, over every scenario: `executor` — an app-log record `default executor: …` other than
`daemon workers` (the app kept asyncio's stock executor: BR-110, BR-640); `cloud_glue` — `cloud: the Java glue is missing`
(the play build without its Google Drive glue).

**Ф7 — the new phone inside a session** (track emu-restore, `emutest/restore.py`). The old phone is the emulator as the stand
left it. Once per session, in the first Ф7 scenario and before any `pm clear`, two copies of W1's place file go to the shell's
`/data/local/tmp/pemu-f7/` (`pemuf7a.txt`, `pemuf7b.txt`: no BIP39 word in a name the app shows): copy A with every channel's
record clean at its peer's `remote_ctn` (read settled), copy B after each Ci paid the app a request (each Ci's record one state
further). The new phone: every process of the app stopped and its pids registered (their deaths are the harness's) → the
app's logs written so far judged (and the lines of an `expect_log` fault counted, summed over both halves) → `pm clear`
(`Success`, `files/` empty) → POST_NOTIFICATIONS granted again (its state after the clear measured) → a config without a
wallet (`provision` is refused after the clear: the stand's W1 is never put on the new phone) → a start that unpacks the app
and stops at the wizard's first page → a fault overlaid again when `prove` runs one (Ф7 scenarios are `BOOTS`; `prove` checks
`loaded` after the run) → the new-wallet wizard restores W1 from its seed (name w1, password 135791: `boot` works after it).
After a clear only a scenario marked `F7` may run in the session (else a harness error): S21–S23 and S33 have their own line in
`sessions.txt`. After a clear every boot's `wallet path` lines are judged from the first `load wallet` on (the wizard's
name page opens a storage per name typed), each exactly the new phone's path (F4 below), and an unlock may end on the
restore step over Home (a wallet a fault left waiting for it). A copy is put into Download only by `cp` from `/data/local/tmp`, its sha checked; its choice in DocumentsUI is
proved by the persisted read grant of its document.

**The seed on the new phone** is typed on the app's own keyboard (M3SeedKeyboard; the field is read-only on Android, no IME):
each letter by its key, each word closed by its suggestion chip, the field read back. A scenario declares the seed entry
window (`restore.seed_window`); every item of every polled tree is classified: a word of the seed is allowed only inside the
WCHaveSeed page while the probe says `secure`, or while the page lies wholly off screen (a SwipeView page behind; measured
`seed_words_offscreen`); on screen and not secure is the error «securePage lost»; anywhere else, or after the window, the
error D8' kept. Android's own window flag is read in every seed entry window, once the seed's first word is in (`dumpsys
window windows`: `SECURE` among the app window's `fl=`). `seed_window_flag_secure` keeps one value per window, in the order
the windows opened (`null`: never read in that window). A window without `SECURE` is an error whatever the session's other
windows read, and so is a window whose flag was never read; a session with no seed window has no such value.

**BR-563, BR-564** (track emu-restore). `adb exec-out` passes no exit code of the command it runs: a `run-as` answer must end in
the harness's end mark, else a harness error (what a refused `run-as` answers is measured once per session,
`runas_refused`); no log file at all while a process of the app lives is a harness error. A fault with `expect_log` whose run
found none of its lines is not proven. After `adb reboot` a new `adb logcat` must live and have written the new boot's first
header within 30 s; the shutdown's tail up to that header is judged with the app's pids registered, the new boot without them.
The «Open Wallet» dialog is read only once its rectangle held still on two snapshots, its password field only inside it; a
dialog closed before the password is opened again from the wallet list once (`open_wallet_reopened`). DocumentsUI's nodes are
dumped again until the one wanted is there (≤ 10 s, `docsui_redumps`).

**A reboot inside a session** (`Ctx.reboot`, BR-553): B settled, the logcat so far judged (the pids are used again after it),
`adb reboot`, another boot id and `boot_completed`, the Wi-Fi's route (reset only when it does not come by itself), a new
`adb logcat` into the same file, B rid of the dead connection — it would refuse the app's new one. The stand lives on. The
taps' calibration is kept: a miss at the unlock is a harness error.

**Ф1's ownership rule.** The channel is the app's alone once it holds W1: the stand stops W1's CLI daemon and waits for
its container to be gone (a 60 s bound that fails the stand, never `rm -f`) before the wallet file is touched; the
peer address is rewritten and the file encrypted offline (`--network none`); a scratch copy of it is read back (the
address, the encryption, the channel's ctns = B's) and its sha256 travels in `stand/f1.json`; the CLI's data dir is
removed. Before install the runner refuses a live W1 daemon port, the CLI dir, W1 among B's peers or a channel other
than the stand's; after the start without the probe, W1 must not have reached B; `provision` is refused once W1 was
unlocked in the session (the stand's file is an older state then), and only the regtest copy of W1 is put on the
device (every boot's `wallet path` line must name it).

**Ф6's ownership rule (BR-462).** W1 exists only in the app from the hand-over on — W1's CLI copy is gone as for Ф1 (its
daemon reached no Ci, checked before install), and each Ci holds its one channel at the state the stand left. A Ci's
revoked commitment acts once: S12 takes the first Ci whose funding bitcoind still holds unspent, and five runs per
session at most exist (C1–C5: a `prove` of S12 needs five). The penalty S12 judges comes from `:channelwatch` while the
app's main process is dead: no process of the package between the SIGKILL and `run -f`; past it, logcat must show the job
host starting the background process (never «keeping the app awake»), `channels checked:`/`done:` from the `:channelwatch`
pid, and no app log of the host pid — else a harness error. Expected values come from bitcoind (`gettxspendingprevout`,
`w1watch`), electrumx, Android and the Ci peers; nothing from the app.

**The seed.** `stand/seedpick.py` draws REF's seeds until none of its words is a word of the app's interface strings
(`qsTr`, `qsTranslate`'s text, `_()`, `ngettext`) or of the gossip aliases; any word of the run's seed seen on a polled
screen is a verdict error (`seed_words_on_screens`), named by the item's class and index, never by the word.
S26's W2 (drawn per run by `emutest/update.py`, none of W1's words) is not that seed: the detector (D8',
`seed_words_on_screens`) and the per-word redaction know W1's words only (`stand.seed_words`), so one or two of W2's
words on a screen or in a text are neither counted nor masked — only a run of three or more BIP39 words is; W2 is a
throwaway regtest seed (the evidence records only its number of draws).

## Evidence

`<main checkout>/.apk-build/emulator-runs/<commit>-<stamp>-<target>/` — one run's alone: a second run of the commit started
in the same second is refused before any queue (exit 2). For a smoke, its `part-<k>/` each: `verdict.json`,
`verdict.txt`, `logcat.txt`, the build log, and per failed check the probe's tree and a screenshot. The probe's raw replies stay in
`/dev/shm/pemu-<run>` and die with the run. Every text copied to disk — the trees, the uiautomator dumps, the verdict,
the logcat and the emulator's log (line by line) — is redacted against the run's invented seed and any run of three
BIP39 words, inside one text and across consecutive items of a tree (a seed page shows one word per item); a screen
whose text was masked, or a secure one, is not photographed. S41 has an exception of its own (`Run.shot` in `s41.py`): three
common words in a row of the swap window are BIP39 words, so its text is masked on a screen that shows no seed; S41 photographs a
screen that is not secure and holds no word of the run's seed, masked or not. The verdict records the sha256 of the APK, the scenario
and fault files, the trees of `emutest/` and `testkit/`, `allowlist.txt`, the stand (`stand.sh` + `stand/`), REF and the image IDs: a
change of any of them invalidates a proof.
A new file in `emutest/` (BR-732: `closing.py`) changes `harness.emutest` too, and so the hash differs from that of every older
proof. Those proofs stay in force as long as no older scenario imports the new module and no old file changed: the code they ran is
byte for byte the same. No code checks this — `smoke-gate` compares the hashes of one smoke's parts among themselves, never with a
proof; whoever adds a file says it here, and the release's smoke runs every scenario on the new set anyway.
The same of the stand: `stand.sh` has a block (BR-871, B serves swaps) that runs only in a session with S41, so `harness.stand` differs
from that of every older proof. The proofs of S1–S40 stay in force: in their sessions the block is skipped, and it is all that this
change added to the stand.
A record without `harness.stand` predates BR-459 and is not a proof for any later tip
(`make verdict` reports it as `harness.stand missing`).

**The release gate** (BR-534). `make -C contrib/platurum/release release TAG=…` builds nothing unless `emu.py
smoke-gate` finds here ONE run of the tag's commit, whole: as many parts as its division has sessions, each in the dir of
its number, all with the same run id, division, `ref` (the commit's full sha), `apk.sha256`, images, Android version and
`harness.{emutest,testkit,allowlist,stand,commit}`; each `target` smoke, `result` green, `exit` 0, without a problem found
by `verdict.validate` (the check of `make verdict`), its scenarios exactly its session's; no `ONLY=`; `harness.commit` not
ending in `-dirty` (those were edited tests, of no commit; a clean copy of another commit is accepted); and what RAN covers
every scenario of the harness at that commit (its `scenarios/s<n>.py`); BR-651: a part (or a run of `format` 1) that installed
a previous release (`apk.previous`, S26) installed the release the commit updates — the highest tag v<a>.<b>.<c> below the
commit, a tag on the commit itself not one (`emu.py` `default_previous`): a smoke with `PREVIOUS=` another release is refused
in words naming both. Parts of different runs never make a smoke: a red
scenario is not made up for by another run of it. A run of before BR-553 — `format` 1, one session, `verdict.json` in the
run's own dir — is judged by the rules it was written under. So the smoke is run on the commit that is then tagged — the version already raised and committed —
from a checkout without changes here (release README, "The release order": version commit → smoke → tag → release).
A scenario red once and green on its retry is accepted, and the gate says so under the run it took: `retried: S<n> (part-<k>)
was red, then green on its second try; first red: …` (BR-724; printable ASCII) — whether that red is a finding is decided by
who releases, before the tag is signed.
Its refusal names `make -C contrib/platurum/emulator smoke REF=<sha>` and, one line each, why every run of that commit
here was not accepted. It lives in `emu.py`, not in `emutest/`, so it is not part of `harness.emutest`.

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

## Measured 06.12.2026 by track emu-money-1 (BR-459): Ф1 and S5–S9

The emulator build of `ab3eebf3f` (`…-035751-x86_64-ab3eebf3f-emu.apk`), image `2725a5ee2970` (electrum-android-emu:2,
API 34), stand image `c6e3d6559d8c`. Evidence: `.apk-build/emulator-runs/ab3eebf3f-20261206-*`.

| | question | answer, measured |
|---|---|---|
| M1 | how long does the stand take with Ф1? | 80–143 s from the stand's start to the runner (11 sessions of 06.12; the stand alone, without an emulator: 112 s) |
| M2 | does B accept W1's channel? | yes, with `lightning_listen` set (a listening node has no recoverable channels); W1's CLI opens 0.02 BTC pushing 0.005 BTC, both sides OPEN after 1–3 blocks |
| M3 | does the app reach B after the hand-over? | yes, at the rewritten `10.0.2.2:9735`: B lists W1's node, `peer_state GOOD`, within the live gate's first read |
| M4 | the seed's denylist | 356 words (354 from the interface strings + 2 of the gossip aliases); 5 and 14 draws on two runs; no seed word on any polled screen (`seed_words_on_screens = 0` in every verdict) |
| M5 | the shade and the process by `dumpsys` | `NotificationRecord(… pkg= id=`, `when=`, `android.text=String (…)`, `curProcState=`, `isFrozen=` as hold-on-create read them; excerpts in `fixtures/`; the device's `date +%s%3N` works |
| M6 | S8 under its fault | no hold notification; B's `lnpay` at +180 s fails at once (`success: false`), B's side unchanged; with the hold: id 2 «Waiting for 1 payment» within 0.1 s, `isFrozen=false` in all 44 samples |
| M7 | S6's fee rate | the config's `feerate:5000` gives ConfirmTx «Target 5 sat/vB»; bitcoind reads 5.36–5.67 sat/vB (the app's fee is computed for an estimated size above the real one) |
| M8 | S7's first press after S6 | in three smokes the first press on Pay... reached the window inside the button and doPay never logged «About to pay»; the next press paid. S7 presses again (≤ 3) when no new «About to pay» appears within 6 s and shows the count as `s7.presses_ignored` in every verdict (red when > 0); never seen in `prove S7` (S7 right after boot). Cause not found |
| M8' | (08.12, track keyboard-tap-104) the cause of M8 | the probe's tree before the lost press held a modal «Close Platurum?» (main.qml `onClosing`: Back on Home) left by the harness after S6; the press outside a modal dialog only closes it. `away.back_home` now gives the screen 3 s to reach Home before each Back and answers a «Close Platurum?» left on Home «No» (`close_app_dismissed` in the measurements); S7 presses ONCE and checks that no popup is open (`s7.no_modal`) |

Sessions on that image (the final runs): smoke S1–S9 11.1 min (runner 9.0 min); `prove` S1 5.5 min, S2 4.0, S3 11.1,
S4 7.5, S5 4.2, S6 4.2, S7 4.7, S8 15.6, S9 8.8 (all within the 45-minute bound).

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

## Measured 07.12.2026 by track emu-safety-1 (BR-462): Ф6, the pinned decoder, S10–S12

The emulator build of `6ad340eec` (`…-230959-x86_64-6ad340eec-emu.apk`), image `2725a5ee2970` (API 34), stand image
`c6e3d6559d8c`. Evidence: `.apk-build/emulator-runs/6ad340eec-20261207-*` (the final series, after fix round 1: smoke
`…-131407-smoke`; proves S1–S6 `…-055954` … `…-081330`, S7 `…-105046`, S8 `…-125414`, S9 `…-112313`, S10 `…-093505`, S11
`…-095220`, S12 `…-100735`); the premises in the track's report (P1–P8).

| | question | answer, measured |
|---|---|---|
| E1 | the stand with Ф6, the top-up, the decoder and w1watch | 4.5–6.7 min from the stand's start to the runner (13 sessions of 07.12; was 80–143 s with Ф1 alone) |
| E2 | DocumentsUI on API 34 | «Save to» opens in `Downloads` (the downloads provider); «Show roots» → the device's storage (`ro.product.model`) → `Download`; the next create stays there; a taken name gets ` (1)` |
| E3 | the persisted grant | `dumpsys activity permissions`: `UriPermission{… content://com.android.externalstorage.documents/document/primary%3ADownload%2F<name> …}` with `persisted=0x3`; without `takePersistableUriPermission` `persisted=0x0` (fixtures/) |
| E4 | a place file moved out and back | the next round marks it `gone`; written again only after the app restarts (as of that track; since BR-725 the app comes back to the place by itself) |
| E5 | job 7615 after a SIGKILL | `run -f` starts a fresh main process hosting `ChannelWatchJobService` («starting the background process»), which binds `:channelwatch`; `channels checked:` and `done:` from that pid (fixtures/); the store of penalties is `files/data/channel_watch.sqlite` |
| E6 | the person's «Cancel opening» in the app log | since BR-479 logged at INFO without a traceback: `_open_channel_coroutine: opening cancelled by the user: …` and the opener's `opening cancelled by the user: …` (fixtures/s11-cancel.applog.txt); no allowlist entry needed |

Sessions of the final series: smoke S1–S12 **19.7 min** (runner 14.0); `prove` S1 8.8, S2 7.7, S3 15.1, S4 12.2, S5 8.2,
S6 9.6, S7 8.8, S8 18.8, S9 11.1, S10 16.3, S11 15.2, S12 12.4 (all within the 45-minute bound).

## Measured 10.12.2026 by track emu-open-gate (BR-538): S13–S16

The emulator build of `8bae5486f` (`…-074313-x86_64-8bae5486f-emu.apk`), image `2725a5ee2970` (API 34). Evidence:
`.apk-build/emulator-runs/8bae5486f-20261210-*` (smoke `…-084540-smoke`; proves S13 `…-091327`, S14 `…-095339`, S15 `…-104200`,
S11 `…-115608`, S16 `…-123815`); the track's report.

| | question | answer, measured |
|---|---|---|
| G1 | is the opening window locked twice? | yes: QML (`_placeChosen` from the gate's badge) and Python (`QEChannelOpener._place_chosen`); with no place the probe reads `enabled=false` on «Connect» and «Open Channel...»; one fault opens only one lock, so S13's fault is the QML one (the Python one is hidden behind it). What measures the Python lock instead: the desktop cells `TestTheBackupPlaceFirst` of `tests/qml/test_qml_channel_window.py`, red when `_place_chosen` lets everything through |
| G2 | «Open Channel...» in the probe's tree | twice: `TxDialogButtonBar` and its `M3Button`, the same text — `places.button_states` counts the M3Button only |
| G3 | the places sheet of the badge | its `objectName` sits on the Popup; the probe lists its item, found by `channelBackupSheetFlick` |
| G4 | a held opening whose file is gone | «Backup not saved» 0.5–2.1 s after B lists the held channel (`s14.window.seconds` of the six green verdicts with S14 up to 11.12: `8bae5486f-20261210-072707-smoke` 0.6, `…-080656-smoke` 0.5, `…-084540-smoke` 2.1, `…-095339-prove` 0.7, `3f53d7c9d-20261210-135727-prove` 0.5, `0f35654fc-20261211-083407-smoke` 1.2); after «Cancel opening» B's side of that channel is `FORCE_CLOSING` |
| G5 | «Save manually» | the system chooser `com.android.intentresolver/.ChooserActivity` resumed over the app (fixtures/); BACK returns to «Did you send the backup?» |
| G6 | a held opening after `am force-stop` and a start, its file still gone | the Channels tab's row «The channel with <16 hex of B's id> is waiting for its backup» with Retry / Save manually / Cancel opening, and the tab's dot; with the gate's scan broken the row says «No access to the backup place» (the place, not the opening) and the dot is still there — the dot alone does not tell the gate |
| G7 | the app log's «opening channel» | QEChannelOpener's debug line is in the app log: 0 lines from the presses without a place, 2 from the opening (S13 judges both) |
| G8 | `uiautomator` itself can die | once (`FATAL EXCEPTION: UiAutomation`, «Bad file descriptor», during a `--windows` dump): the detector counted it — a red no smoke retries — until BR-553 (BR-545: another process's exception is no hit) |

Sessions: smoke S1–S16 **27.8 min** (runner 21.3); `prove` S11 16.8, S13 13.5, S14 13.7, S15 14.2, S16 19.3 (both faults; all within the 45-minute bound).

## Measured 11.12.2026 by track emu-sessions (BR-553): a reboot, S17–S20, the smoke in sessions

Image `2725a5ee2970` (API 34). R1–R4: a probe before the plan, the emulator alone with the APK of `0f35654fc`; the rest: the
emulator build of `03bbfeec6` (a commit object of the track), evidence `.apk-build/emulator-runs/03bbfeec6-20261211-*`; the
final series on `222590f0e` (`.apk-build/emulator-runs/222590f0e-2026121*`).

| | question | answer, measured |
|---|---|---|
| R1 | does the device come back from `adb reboot`? | yes: gone after 1 s, adb again after 16 s, `boot_completed` after 30 s (28.2 s in the first session of S18); the emulator's process is the same, `boot_id` another |
| R2 | `adb logcat` | dies with the device; a new one gives the new boot's log from its first line |
| R3 | the Wi-Fi's route, `/sdcard` | back by themselves 35 s after the reboot. BR-580 (14.12): the route read then was any `10.0.2.0/24 … wlan0` line, and the kernel's line in table main comes back with the address alone; the route the app needs is `default via 10.0.2.2 dev wlan0` in wlan0's own table, which a boot can lack for good — the image's `dhcpclient_wifi` and Android's DHCP client race, netd's remove-and-add of the address flushes that table, and the default route's add fails. The harness now reads that route (`wifi_route_ok`), at the start and after a reboot, and turns Wi-Fi off and on when it is absent; a toggle is recorded in the measurements (`wifi_reset`: at, toggles, seconds, ok), a route that never came is a harness error |
| R4 | the app's side | its files, the Download folder and POST_NOTIFICATIONS are kept; no lock screen, the screen on; the app starts at once, the taps' calibration of before holds (S18) |
| R5 | B's connection with the rebooted app | gone from B's peers by the time the device was back (`b_noticed_s` 0.0) |
| R6 | the state in the place file | at B's ctn at the first read after B settled, the app in front or away (S17: 1 → 3 → 5) |
| R7 | B opens a channel 1 s after Android resumed another app (`wait_away`: the launcher resumed at the first read, 0.1 s after HOME, in the proves and the smoke of `14e1eff64`) | accepted, the notification posted and the file written while the app was in the background (before the process freezer's ~10 s, which these runs did not reach); B's channel OPEN once the app is back; the notification goes when the Channels tab is opened |
| R8 | the refusal of `s19-no-allowance` | two lines of the app's log (`ERROR … Exception in …: Exception('not accepting channels')` and its traceback): `expected_log_lines` 2 |
| R9 | `uiautomator dump` while windows change | died once in DocumentsUI (`FATAL EXCEPTION: main`, a NullPointerException of its `childNafCheck`, `…-114050-prove`) and left no dump: `places.uia_nodes` takes it again, three times at most (`uia_dump_repeated`) |

Sessions of the final series on `222590f0e` (`session-seconds.txt` of each): smoke **part-1 S1–S12 21.1 min, part-2 S13–S20
19.2 min** (`…-184201-smoke`; the runner's seconds per scenario in its verdict); `prove` S1 9.5, S2 8.6, S3 15.2, S4 11.7,
S5 8.6, S6 8.3, S7 10.9, S8 20.3, S9 11.3, S10 16.5, S11 15.1, S12 13.2, S13 12.7, S14 16.8 (both faults), S15 12.7, S16 18.7,
S17 15.9, S18 16.3, S19 12.1, S20 11.6 (all within the 45-minute bound). The first `prove` S12 ended in a harness error
at its first boot (`…-005917-prove`: the «Open Wallet» dialog closed before the password, which went into the Wallets page's
search field); the same set again proved both faults (`…-031042-prove`).

## Measured 13.12.2026 by track emu-restore: Ф7, S21–S23, BR-563/564

Image `2725a5ee2970` (API 34). The track's work objects (commit objects of no branch): drafts on `8d24bf912`, `11ac1c82d`,
`0b2ded7f5`, evidence `.apk-build/emulator-runs/{8d24bf912,11ac1c82d,0b2ded7f5}-20261213-*`.

| | question | answer, measured |
|---|---|---|
| F1 | does `pm clear` keep POST_NOTIFICATIONS? | no: `granted=false` after every clear (`f7_notifications_after_clear`); the harness grants it again |
| F2 | a start right after `pm clear` | the clear removes the app's task asynchronously: a start at once was killed («Killing … remove task», 0.1 s, `…-040651-smoke`); 3 s after the clear, and one more start if the first died (`f7_start_retried`) |
| F3 | the new-wallet wizard's name page | opens a storage for every name typed (`wallet path …/files/data/wallets/w`, `…/w1`); Gboard keeps the typed letters as its composing text (`text` empty, `displayText` the letters) until the keyboard goes down, and re-composes a word erased letter by letter («w1walle»): the field is emptied by select-all + Delete and read after Back |
| F4 | where the wizard puts the wallet on a regtest config | `files/data/wallets/<name>`, the mainnet dir (two SimpleConfig at start: `chain=mainnet`, then `chain=regtest`; BR-570): after `pm clear` W1's path is `…/files/data/wallets/w1` (`runner.F7_WALLET_PATH`) |
| F5 | the seed page in the probe's tree | `WCHaveSeed_QMLTYPE_<n>`, the SwipeView's other pages a window's width aside; letter keys are `M3Text` labels inside `M3SeedKeyboard`; a word is closed by its chip; the probe's `secure` true on the page (88–89 trees a run), the page behind off screen (24–25), Android's flag `fl=… SECURE …` (`fixtures/f7-dumpsys-window.txt`) |
| F6 | a refused `run-as` through `adb exec-out` | stdout «run-as: unknown package: …», exit 0 (`fixtures/runas-refused.txt`) |
| F7 | the restore page after a file | «6 channels in the backup», the file in «Backup files the closing is checked against»; «Close» and «Add another backup» lie below the window's edge on a page with no tab bar (`restore.in_window`); the first press on «Add another backup» after DocumentsUI returned changed nothing once (`f7_add_pressed_again`) |
| F8 | S22: justice from the copy | the revoked to_local of C1 spent 8 s after its block, every output W1's; 11–13 app log lines `to_local_for_revoked_ctx` |
| F9 | S23: «Close now from the saved state» without «Request closing» | enabled with the node stopped (its RPC and port refused within 0.2 s); the funding spent by copy B's commitment, ctn 5 = C1's remote ctn; CSV 1008 from the record; our to_local swept to W1 after it |
| F10 | the old phone's copies | copy A: every channel clean at its peer's `remote_ctn` (B 1, each Ci 3); one payment of each Ci moves its ctn by 2 (copy B: 5) |

Session: smoke S21–S23 16.6 min (`0b2ded7f5-20261213-104315-smoke`).

## Measured 17.12.2026 by track emu-offer (BR-632): CLN in the stand, S25

The emulator build of `e0c3c7dfd` (`…-072640-x86_64-e0c3c7dfd-emu.apk`), image `2725a5ee2970` (API 34), CLN v26.06.10
(`CLN_IMAGE` of REF's `regtest-mpp/images.env`). Evidence: `.apk-build/emulator-runs/e0c3c7dfd-20261217-*` (smoke
`…-074521-smoke`, prove `…-075519-prove`).

| | question | answer, measured |
|---|---|---|
| O1 | does CLN start beside the stand's peers? | only with its gRPC plugin off: v26.06.10 listens on 9736 by default (`--grpc-port`), C1's Lightning port — the stand failed «W1 could not open the channel to C1» (`…-072507-smoke`); `--disable-plugin=cln-grpc` |
| O2 | can the harness fill the clipboard? | yes, through the app's own field: Ctrl+A and Ctrl+C by `input keycombination 113 29` / `113 31` copy the Recipient field's text (Qt's clipboard), «Paste» reads it back — every one of the ten pastes of the two runs (`copy` in the measurements) |
| O3 | how does the request reach CLN? | over the app's channel with CLN (a peer announcing 39): «Requesting an invoice…» then «Paying…»; 2.4–2.9 s from the press to the outcome when CLN was tried first, 12.2–13.0 s when B was (the run under `s25-outcome-silent` aside) (B relays no onion message: its 10 s); the direct-connection question never asked |
| O4 | CLN's invoice path | CLN, whose only channel is the app's (private), names itself the introduction node, so the app pays over that channel (as M8_p of `regtest-bolt12`) |

Sessions: smoke S25 9.3 min (S25 189 s, of which 120 s the once-per-session setup: C1–C5 stopped, the place, the
channel of 400 000 sat, 15 blocks to CHANNELD_NORMAL); `prove` S25 18.6 min (all four faults).

## Measured 17.12.2026 by track emu-update (BR-644): S26

REF `fa57c8f18`, the previous release `v1.3.1` (`fa18fde5b`), image `2725a5ee2970` (API 34); harness emutest
`7bd082cf0c20`, the judges of `s26.request` and `s26.backup` as before review round 1 (the faults and the steps the same).
Evidence: `.apk-build/emulator-runs/fa57c8f18-2026121{7,8}-*`.

Sessions: smoke S26 13.2 min (S26 410 s, `…-222252-smoke`); `prove` one fault a session (`ONLY=S26:<fault>`):
s26-fresh-install 25.7 min, s26-history-empty 27.3, s26-channels-lost 26.8, s26-requests-dropped 26.7, s26-balance-zero
27.1, s26-place-forgotten 28.1 (each within the 45-minute bound; the six in one session would not be).

## Measured 23.12.2026 by track emu-lnurl (BR-679): the LNURL-pay service, S29

REF `1f84e98f7`, image `2725a5ee2970` (API 34), CLN v26.06.10; harness emutest `55b733b2`, S29 `59d363a8`. Evidence:
`.apk-build/emulator-runs/1f84e98f7-20261223-114258-prove` … `…-141133-prove` (the twelve proofs, one hash of the harness).

| | question | answer, measured |
|---|---|---|
| L1 | can the device be given a name without a DNS server? | yes: a hosts file bound over `/system/etc/hosts` by the image's `su 0` with the label `system_file`; `ping` and the app resolve it. `adb root` is not needed: it restarts adbd and ends the session's `adb logcat`. The relabelled file cannot be written by the shell again: removed by `su` before the next run |
| L2 | does the app take a CA added to its `certifi/cacert.pem` without a start? | yes: the list is read at every request |
| L3 | does a payment stay on its way while the relay is held? | yes: «Paying…» for the 5 s of the hold, CLN's invoice `unpaid`; the outcome 1.3–1.8 s after the release |
| L4 | the opening's notices | at `1f84e98f7` «New transaction: sent …» twice, 20 s apart, each a snackbar of 5 s over the bottom of any page; the second one took a tap meant for «Next» (`…-113207-prove`, the baseline red). Since BR-715 the opening is told once and the notice stands above a page's bottom buttons; S29 still waits for 25 s without one after its opening, so that the notice it asks the stand for is the one it sees, and a notice over a button is a red (`s29.button_free`) |

Sessions: `prove ONLY=S29:<fault>` 12.7–15.3 min each (three runs of S29 of about 85 s, the setup 130–145 s once).

## Measured 24.12.2026 by track emu-exact (BR-711, BR-717): S28 and S29 anew

Harness emutest `0e6c4429`, S28 `9fb0edae`, S29 `d18eab12`, image `2725a5ee2970` (API 34). S28's thirteen proofs on REF
`c3b94815a` (`.apk-build/emulator-runs/c3b94815a-20261223-222119-prove` … `…-20261224-023415-prove`), S29's fourteen on
`d138ad248` (`…-20261224-030443-prove` … `…-080117-prove`), the smokes of both on `0e99c2af6` (`…-080110-smoke`, `…-081948-smoke`).

| | question | answer, measured |
|---|---|---|
| N1 | does S29 see BR-715 on the product itself? | yes: on `c3b94815a`, before its cure, `s29.button_free` is red in both tries (`c3b94815a-20261223-214451-smoke`): «New transaction: received 10 000 sat» over «Next» for 5 s; on `d138ad248` and `0e99c2af6` free at the first look |
| N2 | how soon is the stand's payment told? | 3.2–4.2 s after `sendtoaddress` (45 runs) |
| N3 | does `am force-stop` take job 7615 away with no process alive? | yes, `unknown`; `waiting` again once the terms are accepted |
| N4 | a word of the seed on a screen in a proof | once (`d138ad248-20261224-063432-prove`, exit 3 with the fault proven): the service's refusal «xqz range» holds a BIP39 word, and the seed drawn held it too. Only a run whose amount is out of the service's range shows it; proven again by a run of its own |

Sessions: `prove ONLY=S28:<fault>` 14.5–17.9 min, `prove ONLY=S29:<fault>` 12.5–14.8 min; smoke S28 9.4 min, S29 11.2 min.

## Measured 25.12.2026 by track emu-close (BR-732): closing a channel, S30–S33

REF `580ba7760`, image `2725a5ee2970` (API 34). Evidence: `.apk-build/emulator-runs/580ba7760-20261225-*`; the measurement before
the scenarios is `…-022618-smoke`.

| | question | answer, measured |
|---|---|---|
| K1 | can a peer be silent and come back? | yes, by its RPC: `close_wallet` — the Lightning port refuses after 0.2 s, the daemon answers; `load_wallet` — the port after 0.5 s, the channel GOOD 12 s later when it was away 45 s. The app dials a silent node ever more rarely (17, 33, 65 s apart), so after a longer silence it takes up to a minute more |
| K2 | what does the app log when a peer goes? | INFO alone («Disconnecting: LightningPeerConnectionClosed()»): no ERROR, no detector hit |
| K3 | how long until a wallet that is behind says so? | the mark in the log 0.4 s after the wallet's load, the row there at the first look at the Channels tab (0.5 s) |
| K4 | the network fee on the stand | regtest's estimate is high: a cooperative close paid 25 350 sat of 220 000, a commitment of the same channel 63 225 |
| K5 | who speaks first when the node returns? | either, BR-329: in most returns the wallet (one of the first four was the node's); the node then closed and proved nothing, and the wallet's 158 115 sat stayed in its commitment |
| K6 | the restore step's sheets | one a silent node, one after another once the whole batch was asked; the last 31 s after the request. A title may read otherwise than «… does not answer», so a sheet is told by the node in it |
| K7 | Home while the wallet synchronizes | has no on-chain part: after a run's blocks a scenario waits for it (`closing.settle_home`), else the next one starts the app again |

Sessions: `prove` S30 8.8 min (one fault, `…-050914-prove`), S31 31.8 (`…-055028-prove`), S32 16.2 (`…-092212-prove`), S33 24.2
(`…-104804-prove`), all four on one set of the harness (emutest `c1f42ba9155f`), each within the 45-minute bound. Smoke of a draft of that
set that differs in S31's docstring alone (`…-033734-smoke`): S30–S32 in one session 13.9 min (S30 56 s, S31 304, S32 89), S33 alone
11.6 (319 s with the old phone's copies). Not measured by the track: S33 in one session with S21–S23, by the numbers about 22 min;
the first whole smoke after the merge measures it.

## Measured 25.12.2026 by track emu-sharelog (BR-747): S34

REF `3e3e482fc`, image `2725a5ee2970` (API 34). Evidence: `.apk-build/emulator-runs/3e3e482fc-20261225-102615-smoke` (red: the file read
through /sdcard), `…-122548-smoke` (green).

| | question | answer, measured |
|---|---|---|
| H1 | is the shared full log whole? | yes: 26 000 490 bytes, one sha256 on the disk, through the provider and in /sdcard |
| H2 | why did /sdcard show 9 to 15 MB of it? | the harness looked at Download through /sdcard ten times a second while the app wrote the file past FUSE («Open with lower FS»): /sdcard then keeps the size of that moment, 30 s later still; the disk and the provider are whole. Who judges a file an app has just written reads the disk or the provider |
| H3 | how long is the work? | with 24 MB of logs: the full log 7.7–7.8 s, the anonymised 12.5 s |
| H4 | does a cancel at the sight of the file delete it? | yes, in every run whose verdict shows the step: «MediaProvider: Deleted … due to app.platurum.test.electrum» |
| H5 | does Android kill the app when a thread ends without detaching from the Java VM? | not shown. pyjnius puts a detach of its own behind every `threading.Thread.run` on Android, so the app's own detach alone cannot be missed (`…-170544-prove`), nor the last reference to the file's uri let go after it (`…-162251-prove`, the code before BR-733's fix round). With `jnius.detach` itself made to do nothing the app lived too, through all five requests and 15 s more, with no fatal signal and none of ART's warnings (`…-175733-prove`; Android 14, x86_64, CheckJNI on). Whether the thread was still attached at its end was not seen, a phone and arm64 were not measured: it does not say the detach is needless. |
| H6 | did 1.4.9 crash after «Share log file»? | yes, BR-755: signal 11 in libpython as the person came back from the chooser, once in some thirty requests (`22d8a97cf-20261225-173855-smoke`, part 3: `s34.alive` red); nine green runs before it had not met the minute of the garbage collector. The fault `s34-window-slot` puts that code back and makes the collector come twice a second: dead at the first return from the chooser, the same instruction of libpython (`8fdc734e9-20261225-203805-prove`) |

Sessions: smoke S34 9.9 min; `prove ONLY=S34`, all four faults proven, 30 min (REF `8fdc734e9`, `8fdc734e9-20261225-203805-prove`); one fault alone 14.0–14.5.

## Measured 26.12.2026 by track share-copy (BR-767, BR-743): S34, who is given the file

Android 14 (API 34). Evidence under `.apk-build/emulator-runs/`.

| | question | answer, measured |
|---|---|---|
| K1 | was the file lost, as the owner saw? | yes, on `90c90534a`: a receiver that deletes the file in Download first and then copies what it was given leaves 0 bytes of 8083606 and of 26000473 («No item at content://media/external/downloads/…»; `90c90534a-20261226-084955-smoke`). With a copy of the wallet's own both logs are back whole (`dd87bba3f-20261226-131144-smoke`) |
| K2 | how does Android hide a file with `is_pending`? | `.pending-<expiry>-<name>`, the expiry 7 days ahead; no list of Downloads shows it, `ls -A` does; published over a taken name it becomes ` (1)`; a delete with `is_pending=1` leaves a published file alone (`90c90534a-20261226-093219-smoke/part-1/s34-measure.txt`) |
| K3 | who holds the grant? | the chooser (`com.android.intentresolver`) while it is open, then the picked app too; only with the address in the intent's ClipData: without it Android lists no grant at all |
| K4 | what if the process of the provider dies while the picked app has the copy open? | Android ends that app: «Killing 12509:com.google.android.bluetooth … depends on provider …SharedFile in dying proc …:sharedfile» (`dd87bba3f-20261226-131144-smoke`, 12:30:23.387). Hence a process of its own: closing the wallet does not end it. A force-stop or an update of the wallet does: on `4fad59327` the wallet's process was killed and Bluetooth, with the copy open, lived on; it was ended 25 s later, by the force-stop (`4fad59327-20261226-144329-smoke`, 14:34:01.98 and 14:34:26.999) |
| K5 | how long does the picked app hold the grant? | as long as its window that was given the file. Messages, Gmail and Nearby Share keep it (12 s, the end of the look); Bluetooth and Chrome close it at once, and Android lists no grant for them any more (`4fad59327-20261226-153726-smoke/part-1/s34-targets.txt`) |
| K6 | what is left of a wallet killed over the full log's file? | 9000741 bytes under a hidden name, in no list of Android's, gone after the next start (`4fad59327-20261226-144329-smoke`) |

## Measured 26.12.2026 by track emu-away (BR-738, BR-749): S35, the end of S31

REF `01a14d68b`, image `2725a5ee2970` (API 34), harness emutest `766fb8b164e2`. Evidence: `.apk-build/emulator-runs/01a14d68b-20261226-*`.

| | question | answer, measured |
|---|---|---|
| P1 | does a payment end while the person is in another app? | yes: B given the preimage 60 s after the leave, its channel at rest with the money 0.5 s later, the process never frozen, one connection all the time, «Sending a payment» in the shade from 9.4–10.6 s after the leave (Android holds a service's notification back for 10 s; shown at once in one run) (`…-035647-prove`) |
| P2 | what happens to the connection then? | the hold ends 1 s after the payment is settled, and an app that is away with nothing on its way closes its connections itself 0.7 s later (`…-005128-smoke`): the connection is owed up to the end of the payment, not to the return |
| P3 | when does Android freeze the app without the hold? | not within 60 s when the person went to ONE other app: the app left last is «previous» (`…-033920-prove`: the fault survived). After three apps in a row at 13.4 s (`…-035647-prove`; Android's log: `freezing … app.platurum.test.electrum`). S8 leaves by HOME alone and sees no freeze under its fault either: its red comes from the peers' pause |
| P4 | does the wallet try another path without the person? | yes: the first forwarder's refusal passed back 28.3 s after the leave, the payment at the payee by the other one 0.1–3.2 s later (`…-025739-prove`, `…-033920-prove`, `…-035647-prove`) |
| P5 | when does a node's list of channels show a payment that is held behind it? | in its channel with the app at once; in its channel with the payee only after the payee has signed. The counters of what is in flight are at 0 again before the app has signed the settlement: whether the app KNOWS is read by the balance (the same choreography over Electrum's nodes in memory) |
| P6 | the wallet's part of a channel its node closed alone, the app stopped (S31) | 141 465 of 158 115 sat in W1: a sweep of 111 vB at the stand's 150 sat/vB, 16 650 sat |

Sessions: `prove` S30 9.3 min, S31 18.3–22.0 (one fault a session), S32 16.0, S33 23.9, S35 17.6; smoke S35 about 10 minutes with the first
pass alone, 13–15 with both and a second try.

## Measured 29.12.2026 by track emu-daily (BR-819, BR-820, BR-821): S36–S40

Image `2725a5ee2970` (API 34), harness emutest `b96541fabd19`. S37–S39 were proven on REF `b74123058` (`.apk-build/emulator-runs/b74123058-20261229-*`),
S36 and S40, as they are since the review, on `b1c6feb25` (`…/b1c6feb25-20261229-*`), where the five ran in one session too.

| | question | answer, measured |
|---|---|---|
| Q1 | when does the record of a payment go into the file? | in seconds from the channel's last change (the app's last `sending revoke_and_ack`): the calm writes it by itself at 5.14–5.16; a quit begun at 3.0–3.1 writes it at 3.17–3.32, in one round; with the quit's round dead (`s36-quit-hands-out-nothing`) nothing is written. The first S36 (`b74123058`) pressed the Yes at the very end of the calm: in its green runs the calm wrote the record (5.2–5.3) and the quit found it there. It proved nothing of the quit |
| Q2 | does `am kill` end the app after HOME? | yes, about 1 s after the first try, no hold being on; the tap on the middle card of Recents starts another process |

Sessions: smoke S36–S40 14.1 min (S36 164 s, S37 23, S38 29, S39 39, S40 113); `prove` S36 13.7, S37 10.7, S38 11.7, S39 15.1, S40 13.2.

## Measured 01.01.2027 by track emu-swap (BR-871): S41

REF `c0e1cbe36`, image `2725a5ee2970` (API 34), harness emutest `b96541fabd19`, S41 `2680fec7`. Evidence: `.apk-build/emulator-runs/c0e1cbe36-20270101-*`.

| | question | answer, measured |
|---|---|---|
| W1 | what keeps the swap window open under Android's Back while its swap is unsent? | the popup's `closePolicy` (`M3DialogBase.qml`, by `allowClose`): with the `allowClose` of `goBack()` in `main.qml` taken away alone the window stayed in all three presses (`…-084151-prove`, the fault survived); with a `closePolicy` that lets Back through it was gone at the first one (`…-120758-prove`) |
| W2 | does the next run find the stand at rest after a fault? | yes, in all six the run after the revert was green; three left a swap unsent: 96 070 sat of B's held until the locktime (72 blocks more), then back at B |
| W3 | what does the claim of a reverse swap cost beside «Mining fee»? | 20 400 sat, in every run that made one, of an estimate of 22 500; under `s41-claim-fee-too-low` alone the estimate was 5 625 |

Sessions: smoke S41 13.7 min (S41 itself 379 s, `…-062628-smoke`); `prove` one fault a session: s41-claim-fee-too-low 27.7 min
(`…-064444-prove`), s41-success-though-refused 23.2 (`…-072436-prove`), s41-never-again 26.3 (`…-092104-prove`), s41-sent-after-cancel 26.3
(`…-095019-prove`), s41-receive-without-server-fee 24.9 (`…-104153-prove`), s41-back-closes 24.1 (`…-120758-prove`, its file as it is now; the five
before it ran beside its first form, which they did not use).

The review's fix round changed `s41.py` after these proofs: the waits before Ok (a fee event hides «Mining fee» and has Ok off for a part
of a second; S41 now waits it out, and presses Ok once more when the event fell on the press itself), what an error leaves in the
verdict, and `s41.held_open` is red when Back was not pressed at all.
Proven again on the file as it is now: `s41-receive-without-server-fee` (`48ac4dfcf-20270101-151912-prove`) and `s41-back-closes` (`48ac4dfcf-20270101-154330-prove`). The proofs of
the other four stay in force, though the hash of S41 differs: their fault files and the judges of their checks are byte for byte the
same, and the waits and the second press decide when a swap begins, not what is judged.
