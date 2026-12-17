# Slovenian (sl_SI) glossary

Source of the terms: Electrum's existing Slovenian catalog (`electrum.po`, sl_SI). It is very small (about 70 strings:
Napaka, Znesek, Naslov, Stanje, V redu, Prejemnik, Opis, Sporočilo, Zgodovina, Pošlji, Prejmi, Shrani, Geslo,
Provizija, Niste povezani, Prosim vnesite geslo, Sinhroniziram..., Nakazilo je poslano.); every other term is the usual
one of Slovenian wallet and phone apps.

## Conventions

- **Address**: formal "vi" (catalog: "Prosim vnesite geslo", "Niste povezani"). Instructions in the 2nd person plural:
  "Vnesite…", "Poskusite znova", "Izberite…". Questions: "Ali res želite…?" (avoids the gendered "Ste prepričani").
  Never "ti" in sentences.
- **Buttons, menu items and switch titles**: short imperative as the catalog's buttons ("Pošlji", "Prejmi",
  "Shrani"): "Odpri kanal", "Zapri kanal", "Zamrzni", "Odmrzni", "Podpiši", "Objavi", "Povišaj provizijo",
  "Prekliči", "Uredi". Confirmation button: "V redu" (catalog). Setting titles take no final period.
- **Progress texts**: 1st person present as the catalog ("Sinhroniziram..." → "Podpisujem transakcijo...",
  "Povezujem se...", "Nalagam..."); the source's "..." or "…" is kept as is.
- **Status after a colon** ("Proxy: enabled"): lower-case neuter, which fits any subject: "vklopljeno",
  "izklopljeno", "povezano". A standalone status label starts with a capital: "Vklopljeno", "Nepotrjeno",
  "Zamrznjeno", "Plačano", "Neplačano", "Poteklo".
- **Never translated** (Latin letters as is): sat, sats, BTC, mBTC, msat, Lightning, Bitcoin, Electrum, Tor, LNURL,
  PSBT, BOLT11, xpub, SegWit, CPFP, RBF, Nostr, HTLC, TrustedCoin, Mempool (fee method), Wi-Fi, PIN. The catalog has no
  Lightning string, so "Lightning" stays in Latin letters after the noun: "kanal Lightning", "račun Lightning",
  "omrežje Lightning", "stanje Lightning". The app's name (Platurum) stays as is; Electrum is masculine.
- Quotation marks for UI names: „…“ ("gumb „Pošlji“").
- **Plural forms** (nplurals=4): form 0 = 1, 101, 201… (n%100==1); form 1 = 2, 102… (dual); form 2 = 3, 4, 103…;
  form 3 = 0, 5–100… (genitive plural). Because form 0 also serves 101, 201…, the count stays in every form.
  Nominative: 1 blok / 2 bloka / 3 bloki / 5 blokov; 1 potrditev / 2 potrditvi / 3 potrditve / 5 potrditev;
  1 transakcija / 2 transakciji / 3 transakcije / 5 transakcij; 1 vozlišče / 2 vozlišči / 3 vozlišča / 5 vozlišč;
  1 kanal / 2 kanala / 3 kanali / 5 kanalov; 1 soležnik / 2 soležnika / 3 soležniki / 5 soležnikov.
- **Time spans** (`delta_time_str`) are used ONLY inside "{} ago" = "pred {}" (the future has its own keys since
  BR-213), so the spans are written in the instrumental (BR-444; "{} nazaj" was a colloquial calque), the dual
  included: "pred približno 1 minuto / 2 minutama / 3 minutami / 5 minutami", "pred približno 1 uro / 2 urama",
  "pred približno 1 dnem / 2 dnevoma / 5 dnevi", "pred več kot 2 letoma / 5 leti", "pred manj kot minuto".
- Blocks after "in" / "within" (time to confirmation): "čez {} blok" (accusative), "V {} bloku / blokih" (locative).

## Terms

| English | Slovenian | note |
|---|---|---|
| wallet | denarnica | |
| wallet file | datoteka denarnice | |
| watching-only wallet | denarnica samo za opazovanje | |
| multisig wallet | denarnica z več podpisi | |
| keystore | shramba ključev | |
| cosigner | sopodpisnik | |
| hardware device | strojna naprava | |
| firmware | vdelana programska oprema | |
| seed | seme | (gen. semena) |
| seed phrase | fraza semena | |
| seed word | beseda semena | |
| passphrase | dodatna fraza | optional extension of the seed; not "geslo" (password) |
| password | geslo | catalog |
| master key | glavni ključ | |
| private key | zasebni ključ | |
| public key | javni ključ | |
| derivation path | pot izpeljave | |
| script type | vrsta skripte | |
| address | naslov | catalog |
| receive address | naslov za prejemanje | the user's own |
| label | oznaka | |
| contact | kontakt | catalog ("Nov kontakt") |
| transaction | transakcija | |
| local transaction | lokalna transakcija | |
| input / output | vhod / izhod | |
| change (tx) | vračilo | |
| refund | povračilo | ≠ change |
| coin (UTXO) | kovanec | |
| funds | sredstva | catalog ("Premalo sredstev") |
| amount | znesek | catalog |
| balance | stanje | catalog |
| fee | provizija | catalog |
| fee rate / feerate | stopnja provizije | sat/vB; never an exchange rate |
| mining fee | rudarska provizija | |
| relay fee | provizija za posredovanje | |
| bump fee | Povišaj provizijo | button |
| Manual (fee method) | Ročno | set by hand |
| ETA / Mempool (fee methods) | ETA / Mempool | kept |
| confirmation | potrditev | |
| confirmed / unconfirmed | potrjeno / nepotrjeno | |
| not verified | ni preverjeno | SPV; ≠ unconfirmed |
| frozen | zamrznjeno | deliberately frozen by the user |
| Freeze / Unfreeze | Zamrzni / Odmrzni | buttons |
| sign | podpisati / Podpiši | |
| signed / unsigned / partially signed | podpisano / nepodpisano / delno podpisano | |
| broadcast | objaviti / Objavi | send to the network |
| broadcasting | objavljanje | |
| sweep | prenesti sredstva | take funds from keys/outputs; Sweep transaction = Transakcija prenosa sredstev; ≠ claim (prevzem) |
| dust (outputs) | prah (izhodi prahu) | |
| relay fee too low / below relay fee | pod provizijo za posredovanje | |
| parent / child transaction | nadrejena / podrejena transakcija | CPFP |
| preimage | predslika | |
| pair (device) | seznaniti | |
| block | blok | |
| block header | glava bloka | |
| blockchain | veriga blokov | |
| fork (chain) | razcep | |
| on-chain | na verigi | "sredstva na verigi", "plačilo na verigi" |
| Lightning | Lightning | kept, after the noun |
| Lightning Network | omrežje Lightning | |
| map of the Lightning Network / network graph / network map | zemljevid omrežja Lightning / graf omrežja / zemljevid omrežja | |
| channel | kanal | |
| open channel | Odpri kanal | button; history label "Odprtje kanala" |
| close channel | Zapri kanal | button; history label "Zaprtje kanala" |
| force-close | prisilno zapreti / Prisilno zapri | |
| delete channel | Izbriši kanal | removes a closed channel |
| channel backup | varnostna kopija kanala | |
| static backup | statična varnostna kopija | |
| recoverable channel | obnovljiv kanal | |
| funding transaction | transakcija financiranja | |
| claim transaction | transakcija prevzema | |
| commitment transaction | transakcija zaveze | |
| capacity | zmogljivost | |
| liquidity | likvidnost | |
| can send / can receive | lahko pošljete / lahko prejmete | |
| node | vozlišče | |
| node id | ID vozlišča | |
| remote node | oddaljeno vozlišče | |
| peer | soležnik | channel peer = soležnik kanala |
| trampoline | trampolin | "usmerjanje trampolin", "vozlišče trampolin" |
| gossip | gossip | in prose: "lokalno usmerjanje (gossip)"; the label `Gossip` (Network page, home chip) = "Zemljevid omrežja", its value line "zemljevid omrežja %1%" |
| routing / route | usmerjanje / pot | |
| swap | zamenjava | |
| submarine swap | podmorska zamenjava | |
| Submarine Payments | Podmorska plačila | feature name |
| swap provider / swap server | ponudnik zamenjav / strežnik zamenjav | |
| invoice | račun | Lightning invoice = račun Lightning |
| offer (BOLT12) | ponudba | BOLT12 offer (BR-631); «ponudba Lightning», «Plačilo ponudbe»; not «račun» |
| payment request / request | zahtevek za plačilo / zahtevek | |
| Paid / Unpaid | Plačano / Neplačano | invoice statuses |
| Expired / Expiry / Expires | Poteklo / Veljavnost / Poteče | |
| payment | plačilo | catalog uses "nakazilo" for "Payment sent." |
| pay to | prejemnik | catalog |
| send / receive / pay | Pošlji / Prejmi / Plačaj | buttons |
| server | strežnik | |
| proxy | posredniški strežnik | short label "Proxy" |
| auto-connect | samodejna povezava | |
| relay (Nostr) | rele | Nostr relays = releji Nostr |
| network | omrežje | |
| offline / online | brez povezave / povezani | |
| connected / disconnected | povezano / nepovezano | |
| settings / preferences | nastavitve | |
| enabled / disabled | vklopljeno / izklopljeno | |
| plugin | vtičnik | |
| two-factor authentication | dvofaktorska avtentikacija | |
| exchange rate (fiat) | menjalni tečaj | historic rates = zgodovinski tečaji |
| log | dnevnik | |
| crash report | poročilo o zrušitvi | |
| tx (count) | transakcija | plural forms, no abbreviation |
| conf. | potrd. | abbreviation of potrditev |
| account (BIP39 / derivation) | račun | only in the BIP39 recovery screens; elsewhere račun = invoice |
| seed extension / custom words | razširitev semena / besede po meri | |
| outpoint (funding) | izhod financiranja | |
| SCID alias | vzdevek SCID | |
| payment hash | zgoščena vrednost plačila | |
| just-in-time channel | sprotni kanal | "Potrdi sprotni kanal", "da se kanal odpre sproti" |
| withdraw (LNURL) | dvig / Dvigni | |
| Max (button) | Največ | |
| Ok | V redu | |
| Copy / Copied! / Share / Paste / Scan | Kopiraj / Kopirano! / Deli / Prilepi / Skeniraj | buttons |
| Technical properties | Tehnične lastnosti | |
| State / Status (labels) | Status | not "Stanje" (= balance) |
| unmatured | nedozorelo | coinbase not yet spendable |
| biometric authentication | biometrična avtentikacija | |
| mine / swap / accounting / reserve / billing (tx tags) | lastno / zamenjava / računovodstvo / rezerva / obračun | |
| Text size / As on the phone / %1 % (Settings › Appearance) | Velikost besedila / Kot v telefonu / %1 % | no-break space (U+00A0) before %: "125 %" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Tema ikon / Jantarni pramen / Pletena črta / Trak / Polna silhueta / Vsak dan nova tema | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Deli celotno dnevniško datoteko | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
