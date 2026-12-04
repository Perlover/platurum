# Google Play store listing — the texts of every language (BR-365)

One directory per language Play offers, named by the app's catalogue (`en`, `de_DE`, … — the same names as
`contrib/platurum/locale/po` and `contrib/platurum/release-notes`); the Play language code of each is the ONE table
`PLAY_LANG` of `contrib/platurum/release/play-upload.py`, which the release notes' upload uses too. `eo_UY` has no Play
language and no directory. Each directory holds the three fields exactly as they are sent to Play — UTF-8, no line end
after the last line, no annotations:

| File | Field | Limit (Unicode code points) |
|---|---|---|
| `title.txt` | App name | 30 |
| `short-description.txt` | Short description | 80 |
| `full-description.txt` | Full description | 4000 |

`python3 -I contrib/platurum/play-listing/check.py` checks them (its docstring lists every rule); the cell
`tests/test_play_listing.py` runs it over the tree. Sending them: `make -C contrib/platurum/release play-listings`
(README of the release, "The release command") creates the languages Play does not list yet and never changes a language
Play already lists — en-US was typed by the owner in Play Console and is changed there.

## Where the texts come from

- `en` and `ru_RU`: the approved texts of the brand notes (`play-listing/listing-v3.md`, §2–§4, the Play version: with
  the hidden Google Drive folder bullet; the source-code line «The source code will be published.»). In `ru_RU` five
  terms follow the app's catalogue instead of the approved draft: «ончейн» (three places), «провайдер обмена» (two),
  «совместное закрытие».
- Every other language: translated from en by translator subagents, segment by segment, with the app's own catalogue
  terms (`locale/po/<lang>.po`, `locale/glossary/<lang>.md`); each checked by a blind back-translation (another subagent
  translates the text back without the original; meanings compared); `ru_RU` and `de_DE` read a second time against en.
  No online translator or outside service was used.

Never translated: Platurum, Bitcoin, Lightning, Electrum, Google Play, Google Drive, Syncthing, Nextcloud, LND, Tor,
MIT, LNURL, Perlover Traffic s.r.o., https://platurum.app.

## The sentences a long language drops

The full description is cut into 9 headings and 50 sentences; every language says the same sentences in the same
places. A language whose full text is over 4000 characters drops WHOLE sentences, always from the head of this one list
(least important first) and no more than it needs:

1. No wallet can promise that every payment succeeds. Platurum is built so that fewer payments fail for lack of a route.
2. The app is free.
3. What goes where: the Privacy page at platurum.app.
4. Redesigned for Android, following Material Design 3, in light and dark themes.
5. The first download of the network map takes a few minutes and a fair amount of data, so Wi-Fi is better for it.
6. Open and close Lightning channels.
7. Platurum adds a new Android interface, its own routing work and cooperative channel close with LND nodes.
8. If a route does not work, the wallet remembers where it failed and tries another one.
9. No account, no email, no phone number.
10. Based on Electrum, a Bitcoin wallet developed in the open since 2011: the wallet engine, the Lightning code and the
    format of the recovery words come from there.
11. Fingerprint unlock is optional.
12. Your keys stay with you, and the wallet finds Lightning routes itself, on your phone.
13. There is no Platurum account and no Platurum server.
14. Platurum itself takes nothing.

Never dropped: «Write them on paper and keep the paper in a safe place.» and «Send and receive bitcoin on the
blockchain (on-chain) and over Lightning, with QR codes.» (kept in every language, for the owner), the channel-backup section, what the recovery words bring back and what they may not, the warning for
Electrum users, the scam warning, the privacy and rate-service sentences, that Electrum's developers are not involved,
the license, the fees, the publisher and the website.

In ja_JP, zh_CN and zh_TW the sentences of one line follow each other without a space after full-width punctuation
(«。», «？»); the check refuses such a space there.

## Changing a text

A claim that stops being true is corrected in `en` and `ru_RU` first, then the same sentence in every language
(translated, back-translated); the check runs again. When the source code is published, sentence 38 («The source code
will be published.») changes in every language.
