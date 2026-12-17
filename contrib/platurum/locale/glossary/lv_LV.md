# Latvian (lv_LV) glossary

Terms follow Electrum's existing Latvian catalog wherever it has them.

## Conventions

- **Addressing the user**: polite plural "jūs" (lowercase inside a sentence), verbs in the 2nd person plural:
  "Lūdzu, ievadiet paroli", "Vai tiešām vēlaties dzēst…?", "Jūs varat…". The informal "tu" appears in the old
  catalog only in "Tu sūti / Tu saņem" (swap dialog) — do not spread it.
- **Buttons and menu actions**: the infinitive, as the catalog does: "Saglabāt", "Atvērt kanālu", "Iesaldēt",
  "Atcelt", "Kopēt", "Parakstīt". Instructions in sentences use the imperative ("Ievadiet…", "Pārbaudiet…").
- **Titles and labels**: a noun phrase ("Maciņa informācija", "Komisijas maksa"); a question-title stays a question
  with the infinitive ("Atvērt Lightning kanālu?").
- **Status after a colon**: masculine singular participle/adjective, the catalog's default form that fits any subject
  ("Starpniekserveris: aktivizēts", "Statuss: nezināms"). A status that clearly belongs to one noun may agree with it
  (transakcija → "noņemta").
- **Progress strings** ("Connecting…", "Signing…"): "Notiek …" + noun or 3rd-person present ("Sinhronizējas...",
  "Paraksta transakciju..."), keep the three dots of the source.
- **Never translated, Latin letters**: sat, sats, BTC, mBTC, msat, Electrum, Tor, LNURL, PSBT, BOLT11, xpub, SegWit,
  CPFP, RBF, Nostr, HTLC, SCID, BIP39, Wi-Fi, the app's own name. **Lightning** stays "Lightning" (the catalog never
  translates it: "Lightning kanāls", "Lightning tīkls"). "Trampoline" is written in quotes, lowercase:
  "\"trampoline\" maršrutēšana" (catalog). "Submarine" stays as in the catalog: "Submarine apmaiņa".
- **Bitcoin**: "Bitcoin" as the name/coin ("Bitcoin adrese", "tērēt Bitcoin"), lowercase "bitcoin" only where the
  source is lowercase in running text about amounts.
- **Plural forms** (nplurals=3): form 0 = n ending in 1 but not 11 (1, 21, 31…) → singular; form 1 = all other n ≠ 0
  → plural; form 2 = 0 → plural (same text as form 1). The count placeholder is kept in every form (form 0 also
  covers 21, 31…).
- **Relative time**: "{} ago" = "pirms {}", "in {}" = "pēc {}"; both take the inner time string, so the inner strings
  ("about {} minutes" etc.) are written in the case these prepositions need: genitive singular for form 0
  ("aptuveni {} minūtes"), dative plural for forms 1–2 ("aptuveni {} minūtēm"); "less than a minute" =
  "nepilnas minūtes".

## Terms

| English | Latvian | note |
|---|---|---|
| wallet | maciņš | catalog; gen. maciņa |
| watching-only wallet | maciņš tikai skatīšanai | catalog; "watching-only" = "tikai skatīšanai" |
| standard wallet | standarta maciņš | catalog |
| multisig / multi-signature wallet | daudzparakstu maciņš | catalog |
| two-factor authentication | divpakāpju autentifikācija | catalog |
| seed | sēkla | catalog; "seed phrase" = sēklas frāze |
| seed extension | sēklas pagarinājums | catalog |
| passphrase | paroles frāze | catalog |
| password | parole | catalog |
| PIN | PIN | |
| private key / public key | privātā atslēga / publiskā atslēga | catalog |
| master key / master public key | galvenā atslēga / galvenā publiskā atslēga | catalog |
| keystore | atslēgu glabātuve | catalog |
| cosigner | līdzparakstītājs | catalog |
| derivation path | atvasinājuma ceļš | catalog |
| script type | skripta tips | catalog |
| hardware device | aparatūras ierīce | catalog |
| firmware | aparātprogrammatūra | catalog ("Novecojusi ierīces aparātprogrammatūra") |
| plugin | spraudnis | catalog |
| address | adrese | catalog |
| receive / change / imported addresses | saņemšanas / atlikuma / importētās adreses | catalog: "atlikuma adrese" |
| change (tx change) | atlikums | catalog |
| coin | monēta | catalog |
| transaction | transakcija | catalog (not "darījums") |
| input / output | ievads / izvads | catalog |
| child transaction / parent transaction | bērna transakcija / vecāku transakcija | catalog "bērnu transakcijas" |
| local transaction | vietējā transakcija | catalog; status "Local" = "Vietējs" |
| confirmation | apstiprinājums | catalog |
| unconfirmed | neapstiprināts | catalog "Neapstiprināta" (fem.) for a transaction |
| frozen | iesaldēts | catalog |
| Freeze / Unfreeze | Iesaldēt / Atsaldēt | catalog (buttons) |
| balance | bilance | catalog |
| on-chain | uz ķēdes | catalog ("Uz ķēdes", "rēķins uz ķēdes") |
| amount | summa | catalog |
| fee | komisijas maksa | catalog |
| fee rate | komisijas maksas likme | catalog |
| mining fee | ieguves komisijas maksa | catalog uses plain "Komisijas maksa"; "ieguves" added only where it must be told apart from a server/swap fee |
| relay fee | pārraides komisijas maksa | |
| bump fee | palielināt komisijas maksu | catalog |
| Child Pays For Parent (CPFP) | Bērns maksā par vecākiem | catalog |
| mempool | atmiņas pūls | catalog |
| dust limit | sīknaudas ierobežojums | catalog |
| broadcast (verb) | pārraidīt | catalog; noun "pārraide"; status "Broadcasting" = "Notiek pārraide" |
| sign / signature | parakstīt / paraksts | catalog |
| signed / unsigned | parakstīts / neparakstīts | catalog |
| verify | pārbaudīt | catalog |
| sweep | izslaucīt | catalog |
| invoice | rēķins | catalog |
| offer (BOLT12) | piedāvājums | BOLT12 offer (BR-631); «Lightning piedāvājums», «Piedāvājuma apmaksa»; not «rēķins» |
| payment request | maksājuma pieprasījums | catalog |
| payment | maksājums | catalog |
| pay | maksāt / samaksāt | catalog; button "Maksāt" |
| paid / unpaid | samaksāts / nesamaksāts | catalog "Samaksāts" |
| expired | izbeidzies / derīguma termiņš beidzies | catalog |
| label | etiķete | catalog |
| description | apraksts | catalog |
| node | mezgls | catalog |
| node ID | mezgla ID | catalog |
| remote node | attālais mezgls | catalog |
| peer | dalībnieks | catalog ("attālais dalībnieks", "kanāla dalībnieks") |
| channel | kanāls | catalog |
| open / close a channel | atvērt / aizvērt kanālu | catalog; "Channel closed" = "Kanāls slēgts" |
| force-close | piespiedu aizvēršana; aizvērt piespiedu kārtā | catalog |
| request force-close | pieprasīt piespiedu aizvēršanu | catalog |
| cooperative close | kooperatīvā aizvēršana | catalog |
| channel backup | kanāla rezerves kopija | catalog |
| static channel backup | statiskā kanāla rezerves kopija | catalog |
| short channel ID | īsais kanāla ID | catalog |
| capacity | kapacitāte | catalog |
| liquidity | likviditāte | catalog |
| can send / can receive | var sūtīt / var saņemt | catalog |
| local / remote balance | lokālā / attālā bilance | catalog |
| funding transaction | finansēšanas transakcija | catalog "finansējošā transakcija" / "Finansēšanas izejošais punkts" |
| commitment transaction | saistību transakcija | catalog |
| closing transaction | aizverošā transakcija | catalog |
| claim transaction | saņemšanas transakcija | the swap tx that takes the funds |
| refund transaction | atmaksas transakcija | |
| HTLC | HTLC | catalog |
| preimage | pirmattēls | catalog |
| payment hash | maksājuma jaucējsumma | catalog |
| routing / route | maršrutēšana / maršruts | catalog |
| routing hints | maršrutēšanas padomi | catalog |
| trampoline routing | "trampoline" maršrutēšana | catalog |
| gossip | tenkošana | in prose: "lokālo maršrutēšanu (tenkošanu)"; the label `Gossip` (Network page, home chip) = "Lightning tīkla karte", its value line "Lightning tīkla karte %1%" (BR-439) |
| network graph / map of the Lightning Network / network map | tīkla diagramma / Lightning tīkla karte / Lightning tīkla karte | catalog "Lightning tīkla diagramma"; BR-439: never a bare "tīkla karte" — it reads as a network (interface) card |
| swap | apmaiņa | catalog "Submarine apmaiņa" |
| submarine swap / reverse submarine swap | submarine apmaiņa / reversā submarine apmaiņa | catalog |
| Submarine Payments | Submarine maksājumi | catalog |
| swap provider | apmaiņas pakalpojuma sniedzējs | |
| Nostr relay | Nostr relejs | |
| server | serveris | catalog |
| history server | vēstures serveris | |
| proxy | starpniekserveris | catalog |
| auto-connect | savienoties automātiski | catalog |
| block / block header | bloks / bloka galvene | |
| blockchain | blokķēde | catalog |
| chain tips | ķēdes galotnes | catalog "{} no galotnes" |
| fork | atzarojums | |
| connected / disconnected / offline | savienots / atvienots / nesaistē | catalog |
| settings / preferences | iestatījumi | catalog |
| enabled / disabled | aktivizēts / deaktivizēts | catalog |
| Enable / Disable (button) | Aktivizēt / Atspējot | catalog |
| turn on / off (trampoline, gossip) | ieslēgt / izslēgt | catalog "izslēgt \"trampoline\"" |
| backup | rezerves kopija | catalog |
| restore / recover | atjaunot / atgūt | catalog |
| import / export | importēt / eksportēt | catalog |
| log | žurnāls | catalog ("Skatīt žurnālu") |
| clipboard | starpliktuve | catalog |
| Copy / Paste | Kopēt / Ielīmēt | catalog |
| Scan | Skenēt | catalog |
| Share | Dalīties | catalog |
| Details / Technical properties | Sīkāka informācija / Tehniskie rekvizīti | |
| Total | Kopā | catalog "Kopā nosūtīts" |
| min / max | min. / maks. | catalog |
| OK / Ok | Labi | catalog |
| Done | Gatavs | |
| crash report | kļūdas ziņojums | catalog |
| Fiat | valsts nauda | catalog |
| base unit | pamata vienība | catalog |
| SLIP39 share | daļa | "Share #{}" = "Daļa #{}" |
| mnemonic | mnemonika | |
| resolve (address, LNURL, hostname) | atrisināt | "Neizdevās atrisināt adresi" |
| withdraw / withdrawal (LNURL) | izmaksa | "LNURL izmaksas pieprasījums" |
| anchor output | enkura izvads | |
| timeout | noildze | catalog "iestājās noildze" |
| pair (hardware device) | savienot pārī / izveidot pāri | |
| just-in-time channel | tūlītējais kanāls | "Apstiprināt tūlītējo kanālu" |
| forward / reverse swap (max) | tiešā / reversā apmaiņa | "Maks. tiešā apmaiņa" |
| biometric authentication | biometriskā autentifikācija | |
| theme (System / Light / Dark) | motīvs (Kā sistēmā / Gaišs / Tumšs) | |
| legacy / wrapped / native segwit (script types) | mantotais / ietītais segwit / natīvais segwit | multisig = "daudzparakstu" after the adjective |
| Mined at (block position) | Iekļauts blokā | |
| Manual (fee method) | Manuāli | set by hand |
| Rate (fee picker) | Likme | fee rate |
| custom words (seed extension) | papildu vārdi | catalog |
| fingerprint | pirkstu nospiedums | catalog |
| Billing (2FA) | norēķini | |
| <no label> | <nav etiķetes> | |
| Text size / As on the phone / %1 % (Settings › Appearance) | Teksta lielums / Kā tālrunī / %1% | no space before %: "125%" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Ikonu motīvs / Dzintara šķipsna / Pīta līnija / Lente / Blīvs siluets / Katru dienu jauns motīvs | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Dalīties ar pilnu žurnāla failu | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
