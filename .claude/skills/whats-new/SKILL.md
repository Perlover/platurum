---
name: whats-new
description: "How this wallet app tells people what is new after an update. Use when a release is prepared (a version bump, the What's new notes, the release notes for Google Play), when asked to write, translate, shorten, drop a line from or check the release notes in contrib/platurum/release-notes, or when a track adds a feature that should get a red dot leading to it. Covers: the notes made from the git log since the previous tag in plain user words, one text for the app's sheet and the store, en plus 34 languages by translator subagents with a blind back-translation, check.py; the dot as a NEWS_ITEMS row in qenews.py, News.lit on every node, the shared M3Badge, News.markSeen, its cells. Not for translating interface strings of the catalog in contrib/platurum/locale. RU: что нового, заметки выпуска, список изменений для Google Play, красная точка новинки, новая версия приложения."
---

# What's new — the red dots and the release notes

Two halves of one promise: after an update nothing opens by itself; red dots lead the person to what is new, and the
"What's new" sheet (About → the version row) says it in plain words. Both live in `electrum/gui/qml/qenews.py`; read
its docstring first — it is the contract, this skill is the procedure.

## Constraints (every run)

- **Translations are made by subagents of the session**, never by an online translator or another outside service:
  the notes describe work that is not released yet.
- **One text for every build of the version** (the store build and the site build read the same file), so a feature
  that exists in one build only is described in general words, and no service or company is named.
- **Line N is the same change in every language** — a change that misses the release must be removable as one line;
  `check.py` refuses a file whose item count differs from en.txt.
- **No money figures and no node names** in the notes: a figure a person relies on as money must be exact in every
  language and is the app's to show, not the notes'.
- **A dot only where the person opens something** — the dot goes out only when that item is opened, so a dot on an
  action button or on a feature without a page would never go out the intended way.

## Part 1 — a red dot for a new feature

### The model (qenews.py)

- A **news item** is a place the person must OPEN for its dot to go out. It has an `id`, a `path` (the chain of nodes
  from the top item, e.g. `settings/lightning/swap`) and `since` (the version that ships it).
- The release notes are the built-in item `whatsnew` at `settings/about/version` (the Settings tab → the "About" row →
  the version row). Every later item is a row of `NEWS_ITEMS = (NewsItem(id, path, since), …)`.
- A **node** is lit while any lit item's path starts with it; `News.lit` is the list of lit nodes (signal
  `litChanged`). An item is lit while `installed_from < since <= current` and its id was never opened — so a fresh
  install of `since` or later never sees it (everything is new to it).
- Stored in the app's config, never in a wallet (`electrum/simple_config.py`): `platurum_news_installed_from` (written
  once, by the QENews constructor), `platurum_news_seen` (`id → version`), `platurum_whatsnew_from`.
- Only the person's own opening of the item puts its dot out: `News.markSeen('<id>')`. Opening a parent page, a start,
  a timer — never.

### The rules for a new dot

- Where the dot goes: Constraints above — an item that opens (a page, a sheet), not a button that acts (pay, send,
  delete).
- At most one new item per tab per release. A feature without a place to open gets no dot — the notes tell about it.
- Only the items of the chain show a dot, one per node; no other way to the same page gets one.
- While the app handles a payment link from outside, the Settings tab draws no dot (already handled in
  `WalletMainView.qml` `_settingsBadge`; keep it that way for any new top node).
- A row of `NEWS_ITEMS` lives two releases after `since`; then remove the row (the QML bindings may stay: a node no
  path reaches never lights).

### Steps

1. **The row.** In `qenews.py`: `NEWS_ITEMS = (NewsItem('<id>', '<node>/<node>/<leaf>', '<version that ships it>'),)`.
   Node names are fixed code words, not texts. `since` is the version AFTER the bump of this release
   (`PLATURUM_VERSION` in `electrum/version.py`).
2. **Every node of the path shows the dot**, with the ONE shared element — never a new dot:
   - a tab of the bottom bar: the model's `badge` field of `M3NavigationBar` (see `WalletMainView.qml`,
     `_settingsBadge` = `News.lit.indexOf('settings') >= 0`); a tab whose `badge` is already bound to another dot (the
     Channels tab: `_channelsBadge`, the channel-backup alert) combines the two,
     `<existing> || News.lit.indexOf('<node>') >= 0`, never replaces it;
   - a list row: `M3ListItem { badge: typeof News !== 'undefined' && News !== null && News.lit.indexOf('<node path>') >= 0 }`
     (see `SettingsTab.qml`, the "About" row, and `AboutPage.qml`, the version row);
   - both draw `controls/M3Badge.qml` (colour `m3.badge` of `M3Theme.qml`; size and place are the element's, do not
     restyle).
3. **The item puts its dot out** when the person opens it: call `News.markSeen('<id>')` once the page or sheet was
   created and starts to show (see `AboutPage.qml`: `sheet.aboutToShow.connect(function() { News.markSeen('whatsnew') })`),
   not when a parent opens and not when creation failed.
4. **Cells** (`tests/qml/test_qml_whats_new.py`, model: `TestNewsCases.test_a_later_news_item`): the real `QENews` over
   a real `SimpleConfig`, `items=[NewsItem(...)]` passed in — after an update from before `since` the exact list of lit
   nodes; `markSeen('<id>')` writes `{'<id>': '<current>'}` to the config file and empties `lit`; a fresh install of
   `since` never lights it. A new kind of row with a dot gets a scene cell like `TestBadgePlaces` in
   `tests/qml/test_qml_whats_new_scenes.py`. Expected values are literals written by hand, never read from qenews.py.
5. **The notes of the release mention the feature** (Part 2) — the dot leads there anyway.

## Part 2 — the release notes of a version

The same file is shown in the app's "What's new" sheet AND pasted into the store's release notes: ONE text for both, and
for every build of the version (the store build and the site build).

### Where and what

- `contrib/platurum/release-notes/<version>/en.txt` (the reference) + `<catalogue>.txt` for each of the 34 languages of
  `contrib/platurum/locale/po/*.po` (ar_SA … zh_TW) — 35 files, the same names as the previous version's directory.
- Format (checked by `contrib/platurum/release-notes/check.py`): UTF-8, LF, a line end after the last line; every line
  `• ` + one item; 1 to 7 items (usually 3–6; fewer only when the release really is small — never add a line for the
  count), no empty line; at most 500 characters per file (Unicode code points, `• ` and the line
  ends between items counted, the last line end not); no markup, links, emoji; no invisible characters inside a line
  (control and format characters, U+2028/U+2029) except U+200C (ZWNJ, Persian); **every language file has as many
  items as en.txt** — line N is the same change in every language.
- The app shows the notes of versions up to its own `PLATURUM_VERSION` only: the notes of `<version>` are visible in a
  test build only after the version bump.
- The sheet's "Earlier versions" button reads the notes of the older versions bundled in the APK, so never remove an
  older version's `contrib/platurum/release-notes/<version>/` directory: removing it removes that version from
  "Earlier versions".

### Steps

1. **The version bump** (if not done yet): `PLATURUM_VERSION = '<version>'` in `electrum/version.py`, and the cells that
   pin the tree's version move with it — find them with `grep -rn "'<previous>'\|version: <previous>" tests/`
   (the About page's version row, `PLATURUM_VERSION`, the BUILD map, buildozer's versionName, the crash report, the
   shared log, the log header, the start-order cell of "What's new", and in `test_qml_whats_new.py`
   `TestTheTreesVersion` and `TestTheTreesNotesLinter`: the current version, the notes directory they read and the
   version seen before it; the new version goes to the top of `VERSIONS`, and its row, en and ru written by hand, to the
   top of `TABLE`: one cell walks every older version over them). Cells that pass their own version and their own
   temporary notes (`CURRENT` in `test_qml_whats_new.py`, the scenes) do not move. Write in the track's report, BEFORE
   each edit, `<cell> — old → new → <reason>`.
2. **Collect the changes**, oldest first:
   ```
   git log --reverse --date=short --format='%h %ad %s%n%b' v<previous>..HEAD
   git log --reverse --first-parent --oneline v<previous>..HEAD      # one line per merged track
   ```
   Read the commit bodies, not only the subjects. Process in chronological order; **a newer change overrides an older
   one**: a feature changed twice is described in its final state, a fix of something added in the same span is not a
   line of its own, a reverted change is nothing.
3. **Choose what a person notices.** Keep what a user sees or feels. Drop internal work entirely — release and signing
   scripts, builds, tests, tooling, CI, refactors, review rounds, docs. Fold small related changes into one phrase
   ("the channel-opening window …"). Changes planned for the release but not merged yet may be written only if the
   report says so, one line each, so a change that misses the release leaves as one line.
4. **Write en.txt.** One line per change, the most important for the person first, usually 3–6 items (1 to 7). Plain words of
   a user ("a tap on a backup place no longer turns it off"), no technical words — except the name of a protocol a
   person meets on sites and in other wallets, which is named, not paraphrased: "LNURL-auth", "LNURL-withdraw",
   "LNURL", "Lightning address" (the owner, 15.12.2026: "log in to sites" alone does not tell a user it is
   LNURL-auth; in every language the name stays as written, the line around it is translated) — no bug numbers, no calls to action
   ("try"), no praise ("faster", "best"), no quoted button labels, and the Constraints above (say "the cloud backup",
   never the service). Keep en short:
   translations run up to about 1.3 times longer (Tamil, Greek, French, German are the longest; measured on the notes
   of 1.0.1 and 1.0.2, 12.2026), so aim at 360–390 characters of en to keep every language under 500. Say what
   changed for the person, not a promise: "the button is now active when …", not "opening always works when …"; and
   name what failed ("a node where opening a channel failed"), not "a failed node". Describe what the person saw
   before and sees now, not how the code decides ("the button is no longer greyed out after Max", not "the coins Max
   counts now fund the channel"); a line of about 100 characters at most.
5. **Write ru_RU.txt** (the writer of en does it): the terms of `contrib/platurum/locale/glossary/ru_RU.md` and the
   catalog, never of an earlier version's notes (step 6); a no-break space (U+00A0) after one-letter prepositions and
   conjunctions.
6. **Translate the other 33 with translator subagents** (Constraints: no outside service). Groups of 7–10 languages
   per subagent. Give each a brief file with: the en
   text; what each line MEANS (the change behind it, so it translates the meaning); the format rules above; "exactly
   the same number of lines in the same order"; the terms: `contrib/platurum/locale/glossary/<lang>.md` and the
   catalog `contrib/platurum/locale/po/<lang>.po` (grep the words the app itself shows; an EMPTY string there means the
   app shows Electrum's own translation — look it up in the built `.mo` or Electrum's catalog: the tab "Channels" is
   empty in 24 of 34 languages, 12.2026) — never an earlier version's
   `<lang>.txt`, because a term the glossary fixed later stays wrong in old notes and a translator copying it brings the
   old word back (BR-420 renamed th "channel" to «ช่องทาง», the th notes of 1.0.1–1.0.3 still said «ช่อง»: BR-455);
   the glossary also decides how "Lightning" is written — not Latin in every script (ja ライトニング, zh_CN 闪电网络 /
   闪电通道; on 1.0.4 a brief saying "Lightning stays Latin" was caught only by a translator);
   the no-break-space conventions of the previous version's file (Slavic one-letter prepositions; French before
   `: ; ? !` and inside « »), written as the placeholder `⍽` (U+237D) and replaced by U+00A0 afterwards with a small
   script (an invisible character typed by a model is easy to lose); the Persian ZWNJ (U+200C) likewise as `‹Z›`. A
   placeholder left over is refused by `check.py` (BR-576). Ask for at most 480 characters per file: the
   fixes after the back-translation usually make lines longer.
7. **Blind back-translation.** Other subagents receive ONLY the translated files — never en.txt, never this brief —
   and translate them back into English line by line, as literally as English allows, noting anything unnatural.
   Compare every back-translated line with en: a lost condition ("for a week", "whenever"), a changed subject, a wrong
   term — fix the translation (yourself or a translator round), recount. **The same drift in many languages means the
   ENGLISH line is ambiguous**: fix en first, then have that line translated again in every language (on 1.0.2 a
   blind back-translation of all 33 files read "a failed one" as "a broken node" — the fix was in en). After the fix
   round, back-translate the changed lines once more with a fresh subagent.
8. **A second reader for ru_RU and de_DE**: a subagent reads both against en, the meaning of each line, the glossary
   and the catalog, and proposes replacement lines only where something is wrong or unnatural. Apply what it justifies.
9. **Check.**
   ```
   python3 -I contrib/platurum/release-notes/check.py                      # format of every version
   python3 -I contrib/platurum/release-notes/check.py --release <version>  # complete: en + one file per po language
   ```
   Both must print `ok`. Add the version to `TestReleaseNotesOfTheTree` in `tests/qml/test_qml_whats_new.py`
   (complete set of files + `--release <version>` ok) and run the free tier. The release tag refuses a version above
   the floor without complete notes (`contrib/platurum/release/release-tag.sh` runs the commit's own `check.py
   --release`), and the release build counts the files of the version inside the APK
   (`contrib/platurum/build-release-apk.sh`).
10. **The store.** Paste each file into the store's release notes of the matching language (Google Play: "Release
    notes" of the release, per language). Google documents 500 characters per language — verify in the console when
    you paste; check.py holds every file to 500.

### Dropping a line later

A change that misses the release leaves as one line: remove line N from all 35 files (the files are aligned — check.py
refuses a different number of items), keep at least one, take the line out of the
literals of its cells too (the row of the version in `TABLE` of tests/qml/test_qml_whats_new.py), re-run both checks:
```
python3 -I - <version> <N> <<'PY'
import glob, sys
v, n = sys.argv[1], int(sys.argv[2])
for p in sorted(glob.glob(f'contrib/platurum/release-notes/{v}/*.txt')):
    lines = open(p, encoding='utf-8').read().split('\n')[:-1]
    del lines[n - 1]
    open(p, 'w', encoding='utf-8', newline='\n').write('\n'.join(lines) + '\n')
PY
```

### Report of a notes track

The en text in full; the character count of every file; who back-translated which languages and what changed after
the comparison; who read ru and de and what changed; the `git log` lines folded or dropped and why; the planned lines
marked as such.
