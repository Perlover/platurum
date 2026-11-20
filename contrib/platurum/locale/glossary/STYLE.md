# How the app's strings are translated (every language)

The app is a Bitcoin and Lightning wallet for phones (a fork of Electrum with a Material 3 interface). A user reads
these strings to decide what happens to their money. A translation that reads well but changes who pays, how much or
in which unit is the worst possible error; an awkward but exact one is better.

The glossary of each language is `glossary/<lang>.md` next to this file: use its terms everywhere, and add to it when
a new term appears (one line: English — translation — note).

## Keep exactly as in the source

- **Placeholders**: `{}`, `{0}`, `{name}`, `%1`, `%2`, `%n`. Every one of them, the same number of times. You may move
  them within the sentence; never rename, merge or drop one. Which value goes into which placeholder must stay the
  same: in "The maximum amount (%1) is larger than what your channels can receive (%2)" `%1` stays the maximum amount
  and `%2` stays what the channels can receive, whatever the word order.
- **Markup**: tags like `<b>…</b>`, `<br/>`, `<a href="…">…</a>` — the same tags, around the matching words.
- **Line breaks** (`\n`): the same number, and a string that starts or ends with a line break keeps it there.
- **Spaces at the start or the end**: as in the source (the code glues strings together).
- **End punctuation**: a source ending with `.`, `:`, `?`, `!` or `…` ends with the same mark in your script
  (`。` `：` `？` in Chinese and Japanese, `؟` in Arabic and Persian, `;` as the question mark in Greek); a source without
  one gets none.

## Never translate

- Units: `sat`, `sats`, `BTC`, `mBTC`, `msat` — written exactly so, in Latin letters, in every language.
- `Lightning` (the network) stays in Latin letters — UNLESS the existing translations of the app in your language
  consistently translate it (e.g. Chinese 闪电网络): then follow them, so old and new strings agree (the glossary
  says which). `Bitcoin` as a proper name may follow your language's usual spelling; product and protocol names
  (`Electrum`, `Tor`, `LNURL`, `BOLT11`, `PSBT`, `xpub`, `SegWit`, `CPFP`, `RBF`, `Nostr`, `HTLC`) stay as they are.
- The app's own name, wherever it appears.
- Technical identifiers in the text (`node id` may be translated as a phrase, but an example id or address never).

## Meaning first

- Direction: receive ≠ send ≠ pay; incoming ≠ outgoing; "less" and "more" keep their side ("receive {} less" = the
  recipient gets {} less than the amount, NOT "less than {}").
- Negation: keep every "not", "no", "cannot", "never", "without" — a lost negation flips the instruction.
- Which quantity: amount, fee, fee rate, balance, capacity, frozen, unconfirmed are different things — do not swap
  one for a near word.
- Antonyms on buttons: Freeze / Unfreeze, Enable / Disable, Show / Hide — read the code around the reference when a
  button text is chosen by a condition (`frozen ? 'Unfreeze' : 'Freeze'`).
- Short strings (one or two words) are labels, buttons, titles or statuses: read the code at the reference to see
  which, and translate as your language writes that kind of element (an imperative verb for a button, a noun or a
  short status for a label). A status after a colon ("Proxy: enabled") takes the form that fits any subject
  (neutral), because the same word may stand after different labels.

## Short labels that are easy to get wrong (found by the money check)

- `Rate`, `Fee rate`, `feerate`, `Fixed rate` (fee picker) — the FEE RATE (sat/vB), not a fee amount and not an
  exchange rate. `Historic rates` (settings) — the opposite: historic FIAT EXCHANGE rates.
- `Manual` (fee method) — "set by hand", not a handbook. `ETA`, `Mempool`, `Manual` are the three fee methods.
- `Paid` / `Unpaid` — statuses of an invoice (already paid / not paid), not the verb "pay".
- `Frozen` — coins or a channel deliberately frozen by the user (cannot be spent until unfrozen), not "disabled"
  and not "unconfirmed". `Unconfirmed` — not yet in a block.
- `Target total` (CPFP dialog) — the confirmation target for both transactions together (parent + child).
- `Close channel` — a button where it sits in a dialog, a history label ("Channel closing") in Python history code;
  read the reference. `Delete channel` is another action (removes a closed channel from the list).
- `Expiry` — a label (when it expires), not the status "Expired". `Not verified` — not verified (SPV), not "not
  confirmed".
- `receive addresses` — the user's own addresses for receiving, not the recipient's addresses.

## Tone

- The style of a modern phone app in your language: short, plain, polite; address the user the way the existing
  translations of the app in your language do (the glossary says which).
- Do not explain, do not add words that are not in the source, do not leave English words in a sentence unless they
  are in the "never translate" list.
- If the English source looks broken (a typo, a missing word), translate the intended meaning and write a note; never
  "fix" the meaning.
