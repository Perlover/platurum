# Danish (da_DK) glossary

Source of the terms: Electrum's existing Danish catalog (`electrum.po`, da_DK, small: about 350 strings) and the
app's own few Danish strings ("Du har %1 åben kanal", "Vælg den foreslåede node", "Denne kanal kan bruges efter %1
bekræftelse"); where they have none, the usual term of Danish wallet apps.

## Conventions

- **Address**: informal "du" / "din" / "dine", as the catalog does ("Vil du underrettes …?", "din tegnebog",
  "Du kan overskrive det"). "venligst" only where the source says "please" in a request ("Indtast venligst din
  adgangskode" — catalog); otherwise a plain imperative.
- **Buttons and menu items**: imperative, with the accent on loan verbs in -er as the catalog writes them
  ("Kopiér", "Importér", "Eksportér", "Annullér", "Signér", "Verificér"); native verbs plain ("Gem", "Slet", "Luk",
  "Fjern", "Send", "Modtag", "Ryd", "Nulstil", "Anvend").
- **Setting titles** (switches): imperative or noun phrase, no final period ("Brug byttepengeadresser" — catalog).
- **Progress texts**: present tense + the dots exactly as the source writes them ("Synkroniserer...",
  "Signerer transaktion...").
- **Status after a colon** ("Proxy: enabled"): lower-case participle without article, in the form that fits any
  subject: "aktiveret", "deaktiveret", "forbundet", "frosset", "betalt", "udløbet".
- **Errors**: "Kunne ikke …" for "Could not …" / "Unable to …" (catalog "Kunne ikke eksportere historik"),
  "Kan ikke …" for "Cannot …".
- **Never translated** (Latin letters as is): sat, sats, BTC, mBTC, msat, Lightning, Electrum, Tor, LNURL, PSBT,
  BOLT11, xpub, SegWit, CPFP, RBF, Nostr, HTLC, UTXO, TrustedCoin, OpenAlias, Mempool and ETA (fee methods), device
  names (Ledger, Trezor, BitBox02, Jade, Coldcard, KeepKey, Digital Bitbox). The app's own name stays as is.
  Lightning stays in Latin letters (the catalog never translates it); compounds with a hyphen: "Lightning-kanal",
  "Lightning-faktura", "Lightning-betaling", "Lightning-netværket".
- Bitcoin in running text: "bitcoin" for the coins, "Bitcoin-adresse", "Bitcoin-transaktioner" (catalog).
- Plural: 2 forms; form 0 is n = 1, form 1 every other n (0, 2, 3 …).

## Terms

| English | Danish | note |
|---|---|---|
| wallet | tegnebog (tegnebogen, tegnebøger) | catalog; compounds: tegnebogsfil, tegnebogshistorik |
| wallet balance | tegnebogens saldo | |
| watching-only wallet | kigge-tegnebog | catalog "Dette er en kigge-tegnebog"; status "watching only" = "kun kigge" |
| standard wallet | standardtegnebog | |
| multisig wallet | multisig-tegnebog | |
| keystore | nøglelager | |
| cosigner | medunderskriver | |
| seed | seed (seedet) | catalog ("Dit seed er vigtigt!", "intet seed") |
| seed phrase / mnemonic | seedfrase | |
| seed word | seedord | |
| passphrase | adgangssætning | |
| password | adgangskode | catalog |
| private key | privat nøgle (private nøgler) | catalog |
| public key | offentlig nøgle | catalog |
| master public key | offentlig hovednøgle | catalog |
| master key | hovednøgle | |
| derivation path | afledningssti | |
| script type | scripttype | |
| address | adresse | catalog |
| receive addresses | modtageadresser | the user's own addresses for receiving |
| change (output) | byttepenge | catalog "byttepengeadresser" |
| change address | byttepengeadresse | catalog |
| transaction | transaktion | catalog uses both "overførsel" and "transaktion" ("Bitcoin-transaktioner", "Indlæs transaktion"); new strings: transaktion |
| transaction ID | transaktions-ID | |
| child / parent transaction | undertransaktion / overordnet transaktion | |
| input / output | input / output (pl. inputs / outputs) | catalog "Inputs", "Outputs" |
| confirmation | bekræftelse | catalog " bekræftelse", app "efter %1 bekræftelse" |
| confirmed | bekræftet | |
| unconfirmed | ubekræftet | not yet in a block |
| not verified | ikke verificeret | SPV, not "not confirmed" |
| local (transaction) | lokal | |
| frozen | frosset (pl. frosne) | catalog "adresser er frosne"; deliberately frozen by the user |
| Freeze / Unfreeze (button) | Frys / Ophæv frysning | |
| balance | saldo | catalog |
| on-chain | on-chain; label "On-chain" | usual term of Danish wallets |
| blockchain | blokkæde | catalog |
| block | blok (blokke) | |
| block header | blokheader | |
| block explorer | blokudforsker | catalog |
| capacity | kapacitet | |
| liquidity | likviditet | |
| can send / can receive | Kan sende / Kan modtage | |
| amount | beløb | catalog |
| fee | gebyr | catalog "Gebyr", "transaktionsgebyr" |
| fee rate | gebyrsats | sat/vB, not an amount, not an exchange rate |
| mining fee | minegebyr | |
| relay fee | videresendelsesgebyr | |
| bump fee | Forhøj gebyr | |
| exchange rate (fiat) | valutakurs | "Historic rates" = historiske kurser |
| invoice | faktura (fakturaen, fakturaer) | catalog "Fakturaer" |
| offer (BOLT12) | tilbud | BOLT12 offer (BR-631); «Lightning-tilbud», «Betaling af tilbud»; not «faktura» |
| payment request | betalingsanmodning | catalog |
| paid / unpaid | betalt / ubetalt | invoice statuses; catalog "Betalt" |
| expired / expires / expiry | udløbet / udløber / udløb | catalog "Udløbet", "Udløber"; label "Expiry" = "Udløb" |
| payment | betaling | catalog |
| send / receive / pay | sende / modtage / betale | catalog "Send", "Modtag", "Betal til" |
| recipient / payee | modtager | catalog |
| node | node (noden, noder) | app "Vælg den foreslåede node" |
| node id | node-ID | |
| peer | peer (peeren, peers) | channel peer = kanalmodpart |
| counterparty | modpart | |
| channel | kanal (kanaler) | app "åben kanal" |
| open a channel | åbne en kanal | |
| close a channel | lukke en kanal | history label "Close channel" = "Kanallukning" |
| force-close | tvangslukke / tvangslukning | |
| cooperative close | lukning i samarbejde | |
| channel backup | kanalbackup (-backups) | |
| backup | backup (backuppen) | |
| funding transaction | finansieringstransaktion | |
| claim transaction | indløsningstransaktion | |
| refund transaction | refusionstransaktion | |
| commitment transaction | commitment-transaktion | |
| swap | swap (swappen, swaps) | "Lightning swap" = Lightning-swap |
| Swap (button) | Byt | the button on the Channels tab that opens the swap (BR-478); the noun in sentences stays "swap" |
| submarine swap | submarine swap | technical term kept; "Submarine Payments" = Submarine-betalinger |
| swap provider | swap-udbyder | |
| server | server | catalog |
| proxy | proxy | |
| gossip | gossip | local routing |
| trampoline | trampoline | "trampoline routing" = trampoline-routing |
| routing / route / path | routing / rute / sti | |
| network map | kortet over Lightning-netværket | |
| label | mærkat (mærkater) | catalog "&Mærkater"; device label = navn |
| settings / preferences | indstillinger | catalog "Indstillinger" (Preferences); the catalog's "Opsætning" (Settings) is not followed |
| enabled / disabled | aktiveret / deaktiveret | catalog "Aktiveret", "deaktivere" |
| broadcast | rundsende; button "Rundsend"; status "rundsendt" | catalog |
| sign / signed / unsigned | signere / signeret / usigneret; button "Signér" | catalog |
| verify | verificere; button "Verificér" | catalog |
| sweep | feje (ind); button "Fej" | moves all funds from keys into the wallet; the catalog's "Ryd" reads as "clear" and is not followed |
| dust | støv | |
| locktime | låsetid | |
| hardware device | hardwareenhed | catalog "Vælg en enhed" |
| firmware | firmware | |
| pair / pairing | parre / parring | |
| two-factor authentication | tofaktorgodkendelse | |
| share (SLIP39) | andel | group = gruppe |
| relay (Nostr) | relæ (relæer) | |
| fork / chain split | forgrening / kædeopsplitning | |
| history | historik | catalog |
| plugin | udvidelsesmodul | catalog "Electrum-udvidelsesmoduler" |
| connected / disconnected | forbundet / ikke forbundet | catalog "Ikke forbundet" |
| offline / online | offline / online | catalog "Offline" |
| coins | coins | catalog "Co&ins", "alle dine coins" |
| funds | midler | catalog "pengemidler"; "penge" in plain phrases ("Ikke nok penge") |
| preimage | preimage | technical term kept |
| contacts | kontakter | catalog |
| message | besked | catalog |
| Cancel / OK / Close / Save | Annullér / OK / Luk / Gem | catalog |
| Delete / Remove / Copy / Paste | Slet / Fjern / Kopiér / Indsæt | catalog (Paste: usual term) |
| Clear / Reset / Apply / Next | Ryd / Nulstil / Anvend / Næste | catalog |
| Error / Warning | Fejl / Advarsel | catalog |
| Target (fee) | Mål | confirmation target |
| Manual (fee method) | Manuel | set by hand |
| CSV delay | CSV-forsinkelse | |
| log | log (loggen, logge); log file = logfil | |
| sweep transaction | indfejningstransaktion | |
| bump-fee strategy: Preserve / Decrease payment | Bevar betalingen / Reducér betalingen | |
| history labels: Forwarding / Open channel / Close channel | Videresendelse / Kanalåbning / Kanallukning | lnworker history, not buttons |
| PIN | PIN-kode | |
| remote node / remote peer | ekstern node / ekstern peer | |
| rebalance | rebalancere | |
| dust limit | støvgrænse | |
| SLIP39 mnemonic (in error texts) | seedfrase | |
| unmatured (balance) | umoden | immature coinbase coins |
| seed extension / custom words | seedudvidelse / egne ord | |
| authentication / biometric authentication | godkendelse / biometrisk godkendelse | |
| Max (button) | Maks. | |
| pubkey | offentlig nøgle | |
| payment hash / fallback address / routing hints | betalings-hash / reserveadresse / routing-tip | |
| funding outpoint | finansierings-outpoint | |
| initiator (channel) | initiativtager | |
| withdraw (LNURL) | udbetale; button "Udbetal..." | |
| tx output tags: mine / accounting / billing / reserve | egen / bogføring / fakturering / reserve | |
| theme: System / Light / Dark | System / Lyst / Mørkt | |
| Update every (+ "2 hours") | Opdateringsinterval (+ "2 timer") | "Opdatér hver 2 timer" is not Danish |
| Copied! / Share / Paste / Edit | Kopieret! / Del / Indsæt / Redigér | |
| Text size / As on the phone / %1 % (Settings › Appearance) | Tekststørrelse / Som på telefonen / %1 % | no-break space (U+00A0) before %: "125 %" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Ikontema / Ravfarvet streng / Flettet linje / Bånd / Massiv silhuet / Nyt tema hver dag | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Del fuld logfil | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
