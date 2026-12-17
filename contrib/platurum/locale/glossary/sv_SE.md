# Swedish (sv_SE) glossary

Source of the terms: Electrum's existing Swedish catalog (`electrum.po`, sv_SE); where it has none, the usual term of
Swedish wallet apps.

## Conventions

- **Address**: informal "du" / "din" / "dina", as the catalog does everywhere ("Vill du fortsätta?", "Du är offline.").
  Confirmation questions follow the catalog: "Är det säkert att du vill …?"; short "Are you sure?" = "Är du säker?".
- **Buttons and menu items**: imperative, as the catalog ("Spara", "Ta bort", "Kopiera", "Öka avgiften",
  "Öppna en ny kanal", "Verifiera", "Avbryt"). Short confirmation: "OK".
- **Setting titles** (switches): imperative phrase without a final period ("Uppdatera nätverksgrafen i bakgrunden").
- **Progress texts**: present tense + " …" as the catalog writes "Synkroniserar …", "Signerar transaktion …"
  (space before the ellipsis character).
- **Status after a colon** ("Proxy: enabled"): lower-case participle, common gender as the catalog does
  ("proxy aktiverad", "inaktiverad"): "aktiverad", "inaktiverad", "ansluten". No article.
- **Errors**: "Det gick inte att …" (catalog) for "Could not …"; "Kan inte …" for "Cannot …".
- **Never translated** (Latin letters as is): sat, sats, BTC, mBTC, msat, Lightning, Electrum, Tor, LNURL, PSBT, BOLT11,
  xpub, SegWit, CPFP, RBF, Nostr, HTLC, UTXO, TrustedCoin, OpenAlias, Mempool (fee method), ETA (fee method). The app's
  own name stays as is. Lightning is kept in Latin letters (the catalog does so: "Lightning-nätverket",
  "Lightning-faktura"); compounds with a hyphen: "Lightning-kanal", "Lightning-betalning".
- Bitcoin in running text: "bitcoin" (lower case for the coins), compounds "bitcoinadress" (catalog).
- Quotation marks for UI names: as in the source ('Skicka').

## Terms

| English | Swedish | note |
|---|---|---|
| wallet | plånbok (pl. plånböcker) | catalog; compounds: plånboksfil, plånboksnamn, plånbokssaldo |
| wallet balance | plånbokssaldo | catalog |
| watching-only wallet | bevakningsplånbok | |
| standard wallet | standardplånbok | catalog |
| multisig wallet | multisig-plånbok | |
| keystore | nyckellager | |
| cosigner | medsignerare | |
| seed | ordfras | catalog ("&Seed" = "&Ordfras", "Enter Seed" = "Ange ordfras") |
| seed (not as words) | frö | catalog "BIP39 frö"; only where the seed is not words |
| seed word | ord i ordfrasen | |
| seed phrase / mnemonic | ordfras | |
| passphrase | lösenfras | catalog |
| password | lösenord | catalog |
| PIN | PIN-kod | catalog |
| master key / master public key | huvudnyckel / publik huvudnyckel | catalog |
| private key / public key | privat nyckel / publik nyckel | catalog |
| derivation path | härledningssökväg | |
| script type | scripttyp | catalog "Scripttyp" |
| hardware device | maskinvaruenhet | catalog |
| firmware | firmware | |
| pair (device) | parkoppla | |
| two-factor authentication / 2FA | tvåfaktorsautentisering / 2FA | catalog |
| address | adress | catalog |
| receive addresses | mottagningsadresser | the user's own addresses for receiving |
| change addresses | växeladresser | |
| change (output) | växel | catalog's "Change" = "Redigera" is another context |
| address history | adresshistorik | |
| transaction | transaktion | short "tx" after a count = "transaktion/transaktioner" |
| transaction history | transaktionshistorik | |
| child / parent transaction | underordnad transaktion / föräldratransaktion | catalog "underordnade transaktioner" |
| funding transaction | finansieringstransaktion | |
| claim(ing) transaction | inlösningstransaktion | swaps |
| refund transaction | återbetalningstransaktion | |
| commitment transaction | commitment-transaktion | |
| input / output | indata / utdata | |
| dust / dust limit | damm / dammgräns | |
| locktime | låstid | |
| confirmation | bekräftelse (pl. bekräftelser) | catalog; short "conf." = "bekr." |
| confirmed / unconfirmed | bekräftad / obekräftad | catalog |
| local (transaction) | lokal | catalog |
| signed / unsigned / partially signed | signerad / osignerad / delvis signerad | |
| not verified | inte verifierad | SPV, not "not confirmed" |
| balance | saldo | catalog |
| funds | medel | |
| coins | mynt | |
| amount | belopp | catalog |
| fee | avgift | catalog |
| fee rate | avgiftsnivå | sat/vB; "Feerate", "Fixed rate" (fee picker) = avgiftsnivå, never an exchange rate |
| mining fee | miningavgift | |
| relay fee | reläavgift | |
| bump fee | Öka avgiften | catalog |
| fee estimates | avgiftsuppskattningar | |
| fee methods: ETA / Mempool / Feerate / Fixed | ETA / Mempool / Avgiftsnivå / FAST | |
| historic rates | historiska växelkurser | fiat exchange rates; catalog "växlingskurs" |
| invoice | faktura (pl. fakturor) | catalog |
| offer (BOLT12) | erbjudande | BOLT12 offer (BR-631); «Lightning-erbjudande», «Betalning av erbjudande»; not «faktura» |
| payment request / request | betalningsbegäran / begäran (pl. begäranden) | catalog "requests" = "begäran" |
| paid / unpaid | betald / obetald | invoice statuses |
| expiry / expired / expires | giltighetstid / förfallen / förfaller | catalog "Förfallen", "Förfaller" |
| label (user note) | etikett | catalog |
| label (pseudonym in shared logs) | beteckning | not the user's label |
| send / receive / pay | skicka / ta emot / betala | catalog |
| can send / can receive | Kan skicka / Kan ta emot | catalog |
| capacity / receive capacity | kapacitet / mottagningskapacitet | catalog "Kapacitet" |
| liquidity | likviditet | |
| frozen | fryst (pl. frysta) | status that fits any gender; catalog writes "Adressen är frusen" in a sentence |
| Freeze / Unfreeze | Frys / Häv frysning | buttons; "Freeze address" = "Frys adress" |
| enabled / disabled | aktiverad / inaktiverad | catalog |
| broadcast | sända / Sänd | catalog ("Sänd", "Sänder transaktion …") |
| sign / verify | signera / verifiera | catalog |
| sweep | svepa / Svep | catalog "&Svep" |
| on-chain | on-chain | "[Onchain]" = "[On-chain]" |
| Lightning Network | Lightning-nätverket | catalog |
| network map / map of the Lightning Network | nätverkskarta / kartan över Lightning-nätverket | |
| network graph | nätverksgraf | |
| channel | kanal (pl. kanaler) | catalog |
| open channel (button) | Öppna kanal | catalog "Öppna en ny kanal" |
| close channel (button) | Stäng kanal | |
| open / close channel (history label) | Kanalöppning / Kanalstängning | Python history code |
| force-close (noun / verb) | tvångsstängning / tvångsstänga | |
| channel backup | kanalsäkerhetskopia | catalog |
| static channel backup | statisk kanalsäkerhetskopia | |
| node | nod (pl. noder) | catalog |
| node id | nod-ID | |
| node name | nodnamn | |
| remote node | fjärrnod | |
| peer / remote peer / channel peer | motpart / fjärrmotpart / kanalmotpart | |
| trampoline / trampoline routing / trampoline node | trampolin / trampolinroutning / trampolinnod | |
| local routing (gossip) | lokal routning (gossip) | |
| gossip | gossip | |
| route / path | rutt | catalog "Beräknar rutt" |
| swap | swap (def. swappen) | compounds: swapavgifter, swapbelopp, swapserver |
| Swap (button) | Växla | the button on the Channels tab that opens the swap (BR-478); the noun in sentences stays "swap" |
| submarine swap | submarine swap | |
| Submarine Payments | Submarine-betalningar | |
| swap provider | swapleverantör | |
| preimage | preimage | |
| Nostr relay | Nostr-relä (pl. reläer) | |
| server / history server | server (pl. servrar) / historikserver | catalog |
| server is lagging | servern släpar efter | |
| fork / fork detection | fork / upptäckt av forkar | |
| block header | blockhuvud | |
| block | block (pl. block) | |
| blockchain | blockkedja | catalog |
| proxy | proxy | catalog |
| settings / preferences | Inställningar | catalog |
| plugin | plugin | |
| log / log file | logg / loggfil | catalog "Visa logg" |
| crash report | kraschrapport | catalog |
| clipboard | urklipp | catalog |
| scan | skanna | |
| connect / connecting / connected | ansluta / Ansluter / Ansluten | catalog "Inte ansluten" |
| disconnected | frånkopplad | catalog |
| More options (overflow menu) | Fler alternativ | |
| Fatal (header before a message) | Kritiskt | pairs with "Varning" |
| about … | Om … | catalog "Om Electrum" |
| n/a | ej tillgängligt | |
| timeout | tidsgränsen överskreds | |
| Paste / Scan / Share / Copied! | Klistra in / Skanna / Dela / Kopierat! | buttons, toast |
| Ok (button) | OK | |
| Done / Hide / Edit / View | Klar / Dölj / Redigera / Visa | buttons |
| button ending with "..." | verb + " …" | "Pay..." = "Betala …", "Sweep..." = "Svep …" |
| seed extension / custom words | ordfrastillägg / egna ord | |
| watch-only (tag) | endast bevakning | the wallet itself: bevakningsplånbok |
| cooperative close | samarbetsstängning | |
| Request force-close / Local force-close | Begär tvångsstängning / Lokal tvångsstängning | closing methods |
| funding outpoint | finansierings-outpoint | |
| SCID alias / short channel ID | SCID-alias / kort kanal-ID | |
| initiator (channel) | initiativtagare | |
| just-in-time channel | just-in-time-kanal | |
| inbound / incoming liquidity | inkommande likviditet | |
| payment hash / routing hints / fallback address | betalningshash / routningstips / reservadress | invoice details |
| pubkey / node public key | publik nyckel / nodens publika nyckel | |
| withdraw / withdrawal (LNURL) | ta ut / uttag | |
| recipient / provider | mottagare / leverantör | |
| trampoline mode | trampolinläge | |
| Max Forward / Max Reverse (swap provider) | Max framåt / Max omvänd | |
| mined at | minad vid | |
| keystore type / derivation prefix / BIP32 fingerprint | nyckellagertyp / härledningsprefix / BIP32-fingeravtryck | |
| biometric authentication | biometrisk autentisering | |
| OTP secret / authenticator app | OTP-hemlighet / autentiseringsapp | TrustedCoin |
| legacy / wrapped / native segwit | äldre / inkapslad / nativ segwit | script types |
| Terms of Use / Terms and conditions | Användarvillkor / Villkor | |
| tx tags mine / reserve / accounting / billing | egen / reserv / bokföring / fakturering | input/output suffixes |
| password strength Weak / Medium / Strong / Very Strong | Svagt / Medel / Starkt / Mycket starkt | |
| theme System / Light / Dark | System / Ljust / Mörkt | |
| Text size / As on the phone / %1 % (Settings › Appearance) | Textstorlek / Som i telefonen / %1 % | no-break space (U+00A0) before %: "125 %" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Ikontema / Bärnstenssträng / Flätad linje / Band / Fylld siluett / Nytt tema varje dag | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Dela fullständig loggfil | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
