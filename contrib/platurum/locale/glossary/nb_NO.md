# Norwegian Bokmål (nb_NO) glossary

Source of the terms: Electrum's existing Norwegian Bokmål catalog (`electrum.po`, nb_NO); where it has none (the
catalog is small and leaves many strings in English), the usual term of Norwegian wallet apps.

## Conventions

- **Address**: informal "du" / "din" / "dine", as the catalog does ("Ønsker du å fortsette?", "Er du sikker på at du
  vil …?", "lommeboken din"). Polite requests: "Vennligst …" only where the source says "please" in a request the
  catalog also renders so ("Vennligst vent"); otherwise a plain imperative.
- **Buttons and menu items**: imperative, as most of the catalog ("Lagre", "Slett", "Lukk", "Kopier", "Importer",
  "Avbryt", "Øk gebyr", "Bruk"). The catalog's few infinitives ("Kopiere", "Eksportere") are not followed.
- **Setting titles** (switches): imperative or noun phrase, no final period ("Bruk trampoline-ruting").
- **Progress texts**: present tense + "..." exactly as the source writes the dots ("Synkroniserer...",
  "Kringkaster transaksjon..." — catalog).
- **Status after a colon** ("Proxy: enabled"): lower-case participle without article, a form that fits any subject:
  "aktivert", "deaktivert", "tilkoblet", "fryst".
- **Errors**: "Kunne ikke …" for "Could not …" (catalog "Kunne ikke lukke kanal"), "Kan ikke …" for "Cannot …".
- **Never translated** (Latin letters as is): sat, sats, BTC, mBTC, msat, Lightning, Electrum, Tor, LNURL, PSBT,
  BOLT11, xpub, SegWit, CPFP, RBF, Nostr, HTLC, UTXO, TrustedCoin, OpenAlias, Mempool (fee method), ETA (fee method),
  device names (Ledger, Trezor, BitBox02, Jade, Coldcard, KeepKey, Digital Bitbox). The app's own name stays as is.
  Lightning stays in Latin letters (the catalog never translates it); compounds with a hyphen:
  "Lightning-kanal", "Lightning-faktura", "Lightning-betaling", "Lightning-nettverket".
- Bitcoin in running text: "bitcoin" for the coins ("bitcoins" pl., catalog), "Bitcoin-adresse",
  "Bitcoin-transaksjoner" (catalog).
- Plural: 2 forms; form 0 is n = 1, form 1 every other n (0, 2, 3 …).

## Terms

| English | Norwegian Bokmål | note |
|---|---|---|
| wallet | lommebok (lommeboken, lommebøker) | catalog; compounds: lommebokfil, lommebokadresse |
| wallet balance | lommeboksaldo | |
| watching-only wallet | overvåkingslommebok | catalog leaves it in English |
| standard wallet | standardlommebok | |
| multisig wallet | multisig-lommebok | |
| keystore | nøkkellager | catalog leaves "keystore" |
| cosigner | medsignatar | |
| seed | seed (seeden, seeds) | catalog keeps "Seed" ("Bekreft Seed", "BIP39-seeds") |
| seed phrase / mnemonic | seedfrase | |
| seed word | seedord | |
| passphrase | passordfrase | catalog ("Bekreft Passordfrase", "passordfraser") |
| password | passord | catalog |
| private key | privatnøkkel (privatnøkler) | catalog |
| public key | offentlig nøkkel | catalog |
| master key | hovednøkkel | |
| derivation path | avledningssti | |
| script type | skripttype | |
| address | adresse | catalog |
| receive addresses | mottaksadresser | the user's own addresses for receiving |
| change (output) | vekslepenger | catalog ("Change" = "Vekslepenger") |
| change address | vekslepengeadresse | catalog "Vekslepenge-adresse" |
| transaction | transaksjon | catalog |
| child / parent transaction | underordnet / overordnet transaksjon | catalog |
| input / output | inndata / utdata | catalog "utdata" |
| confirmation | bekreftelse | catalog |
| confirmed | bekreftet | |
| unconfirmed | ubekreftet | not yet in a block |
| not verified | ikke verifisert | SPV, not "not confirmed" |
| local (transaction) | lokal | |
| frozen | fryst | catalog "har fryst noen av dine adresser"; deliberately frozen by the user |
| Freeze / Unfreeze (button) | Frys / Opphev frysing | |
| balance | saldo | catalog |
| on-chain | på kjeden; label "På kjeden" | catalog "på blokkjeden" |
| blockchain | blokkjede | catalog "blokkjeden" |
| block | blokk | |
| block header | blokkhode | |
| capacity | kapasitet | catalog |
| liquidity | likviditet | |
| can send / can receive | Kan sende / Kan motta | catalog |
| amount | beløp | catalog |
| fee | gebyr | catalog "Øk gebyr", "transaksjonsgebyret"; the catalog's label "Avgift" is a synonym |
| fee rate | gebyrsats | sat/vB, not an amount, not an exchange rate |
| mining fee | utvinningsgebyr | |
| relay fee | videresendingsgebyr | |
| bump fee | Øk gebyr | catalog |
| exchange rate (fiat) | valutakurs | "Historic rates" = historiske kurser |
| invoice | faktura (fakturaen, fakturaer) | catalog |
| offer (BOLT12) | tilbud | BOLT12 offer (BR-631); «Lightning-tilbud», «Betaling av tilbud»; not «faktura» |
| payment request | betalingsforespørsel | catalog |
| paid / unpaid | betalt / ubetalt | invoice statuses |
| expired / expiry | utløpt / utløp | catalog "Utløpt"; label "Expiry" = "Utløp" |
| payment | betaling | catalog |
| send / receive / pay | sende / motta / betale | catalog |
| node | node (noden, noder) | catalog |
| node id | node-ID | |
| peer | peer (peers) | catalog "Koblet til {} peers"; channel peer = kanalmotpart |
| counterparty | motpart | |
| channel | kanal | catalog |
| open a channel | åpne en kanal | catalog "Kunne ikke åpne kanal" |
| close a channel | lukke en kanal | catalog; history label "Close channel" = "Kanallukking" |
| force-close | tvangslukke / tvangslukking | |
| cooperative close | Lukk med samarbeid | catalog |
| channel backup | kanalsikkerhetskopi (-kopier) | catalog title "Kanal-sikkerhetskopiering" |
| backup | sikkerhetskopi | catalog |
| funding transaction | finansieringstransaksjon | |
| claim transaction | innløsningstransaksjon | |
| refund transaction | refusjonstransaksjon | |
| commitment transaction | forpliktelsestransaksjon | |
| swap | bytte (byttet, bytter) | "Lightning swap" = Lightning-bytte |
| submarine swap | submarine swap | technical term kept; "Submarine Payments" = Submarine-betalinger |
| swap provider | byttetilbyder | |
| server | server | catalog |
| proxy | proxy | catalog |
| gossip | gossip | in prose: "lokal ruting (gossip)"; the label `Gossip` (Network page, home chip) = "Nettverkskart" |
| trampoline | trampoline | "trampoline routing" = trampoline-ruting |
| routing / route / path | ruting / rute / sti | |
| network graph / map | nettverksgraf / kart over Lightning-nettverket | |
| network map | nettverkskart | the label `Gossip` "Nettverkskart", its value line "nettverkskart %1%"; "Ingen node i nettverkskartet …"; NOT "nettverkskort" (= network card) |
| label | merkelapp | catalog "&Merkelapper"; device label = etikett (catalog) |
| settings / preferences | innstillinger | catalog "Electrum-innstillinger" |
| enabled / disabled | aktivert / deaktivert | catalog "aktivere / deaktivere" |
| broadcast | kringkaste; button "Kringkast" | catalog |
| sign / signed / unsigned | signere / signert / usignert | catalog "signere" |
| verify | verifisere | |
| sweep | feie (inn) | move all funds from keys into the wallet; catalog leaves "Sweep" |
| dust | støv | |
| locktime | låsetid | |
| hardware device | maskinvareenhet | catalog |
| firmware | fastvare | |
| pair / pairing | pare / paring | catalog "pare med enheten" |
| two-factor authentication | tofaktorautentisering | |
| share (SLIP39) | andel | group = gruppe |
| relay (Nostr) | relé (reléer) | |
| fork / chain split | forgrening / kjedesplitt | |
| history | historikk | catalog "Historie" is a calque; "historikk" in new strings |
| plugin | programtillegg | catalog "Electrum-plugins" |
| connected / disconnected | tilkoblet / frakoblet | catalog "Tilkoblet" |
| offline / online | frakoblet / tilkoblet; "be online" = være på nett | |
| coins | mynter | catalog "finne mynter for utdata" |
| funds | midler | catalog |
| Ok (button) | OK | existing app translation |
| Copied! / Share / Paste / Scan | Kopiert! / Del / Lim inn / Skann | |
| sweep transaction | feietransaksjon | existing app; button "Sweep" = "Fei inn", "Confirm Sweep" = "Bekreft innfeiing" |
| remote node / remote (SCID alias) | ekstern node / eksternt | existing app "den eksterne noden" |
| master public / private key | offentlig / privat hovednøkkel | |
| seed extension / custom words | seedutvidelse / egendefinerte ord | |
| just-in-time channel | kanal ved behov | |
| preimage | Preimage | Lightning technical label, kept |
| Max (button) | Maks | |
| Technical properties | Tekniske egenskaper | |
| Wallet details | Lommebokdetaljer | |
| Update every (+ "2 hours") | Oppdateringsintervall (+ "2 timer") | "Oppdater hver 2 timer" is ungrammatical |
| Rate (fee picker field) | Gebyrsats | not "Sats" — clashes with the unit sats |
| mine (tx input/output tag) | egen | |
| Text size / As on the phone / %1 % (Settings › Appearance) | Tekststørrelse / Som på telefonen / %1 % | no-break space (U+00A0) before %: "125 %" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Ikontema / Ravfarget streng / Flettet linje / Bånd / Massiv silhuett / Nytt tema hver dag | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Del fullstendig loggfil | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
