# Esperanto (eo_UY) glossary

Source of the terms: Electrum's existing Esperanto catalog (`electrum.po`, eo_UY — small, about 60 strings); where it
has none, the usual term of Esperanto software and wallet apps.

## Conventions

- **Address**: "vi" / "via" (the catalog: "Vi povas transpasi ĝin"). Polite imperative with "bonvolu" for requests
  ("Bonvolu konservi…").
- **Buttons and menu items**: infinitive, as the catalog does ("Fermi", "Forigi", "Nuligi", "Vakigi", "Ĉifri"):
  "Malfermi kanalon", "Plialtigi honorarion", "Konservi", "Konekti", "Skani". Short confirmation button: "Bone".
- **Labels and titles**: noun or noun phrase, capital first letter only ("Sumo", "Priskribo", "Kanalaj detaloj").
- **Setting titles** (switches): infinitive or noun phrase without a final period.
- **Progress texts**: noun or present participle with "…" as in the source ("Kolektado de la protokolo...",
  "Konektante...").
- **Status after a colon** ("Proxy: enabled"): lower-case passive participle in -a, which fits any subject:
  "ŝaltita", "malŝaltita", "konektita", "pagita". No article.
- **Never translated** (Latin letters as is): sat, sats, BTC, mBTC, msat, Lightning, Bitcoin (in prose "bitmono" /
  "bitmonoj" as the catalog writes "Bitmonaj transakcioj" — for the network/protocol name keep "Bitcoin"), Electrum,
  the app's own name, Tor, LNURL, PSBT, BOLT11, xpub, SegWit, CPFP, RBF, Nostr, HTLC, UTXO, Mempool, ETA, TrustedCoin.
- **Lightning** stays "Lightning": "Lightning-reto" (Lightning Network), "Lightning-kanalo", "Lightning-pago". The
  catalog has no translation of it.
- Time spans from `delta_time_str` ("about {} days") are used after "antaŭ {}" / "post {}": nominative is fine in
  Esperanto ("ĉirkaŭ {} tagoj").
- Esperanto plural: form 0 (n = 1) singular, form 1 (every other n, also 0) plural with -j; adjectives agree.

## Terms

| English | Esperanto | note |
|---|---|---|
| wallet | monujo | |
| watching-only wallet | nur-observa monujo | tag "Watch only" = "Nur observi" |
| hardware wallet | aparatara monujo | |
| keystore | ŝlosilujo | |
| cosigner | kunsubskribanto | |
| seed | semo | seed words = semvortoj |
| seed phrase | semfrazo | |
| passphrase | pasfrazo | seed extension |
| password | pasvorto | |
| master key | ĉefŝlosilo | |
| private key / public key | privata ŝlosilo / publika ŝlosilo | |
| address | adreso | catalog |
| receive address | ricevadreso | the user's own address |
| change (output) | restmono | change address = restmona adreso |
| transaction | transakcio | catalog; short "tx" after a count = "transakcio" / "transakcioj" |
| transaction history | transakcia historio | |
| child transaction | ida transakcio | |
| funding transaction | financa transakcio | |
| claim / claiming transaction | postula transakcio | |
| commitment transaction | devontiga transakcio | |
| local (transaction) | loka | |
| confirmation | konfirmo | short "conf." = "konf." |
| confirmed / unconfirmed | konfirmita / nekonfirmita | |
| block / blockchain | bloko / blokĉeno | |
| block header | bloka kapo | |
| tip (of the chain) | pinto | |
| balance | bilanco | catalog |
| amount | sumo | catalog |
| funds | monrimedoj | |
| coin (UTXO) | monero | |
| output / input | eligo / enigo | |
| fee | honorario | catalog ("transakcia honorario") |
| fee rate / feerate | honoraria tarifo | sat/vB, never an exchange rate |
| fixed rate (fee) | fiksa tarifo | |
| mining fee | minada honorario | |
| relay fee | relajsa honorario | |
| bump fee | plialtigi honorarion | button |
| fee estimate | honoraria takso | |
| Manual (fee method) | Mana | set by hand |
| exchange rate / FX rate | kurzo | historic rates = historiaj kurzoj |
| fiat | fiduca valuto | |
| invoice | fakturo | |
| offer (BOLT12) | oferto | BOLT12 offer (BR-631); «Lightning-oferto», «Pago de oferto»; not «fakturo» |
| payment request | pagopeto | |
| request | peto | |
| paid / unpaid | pagita / nepagita | invoice status |
| expired / expiry | eksvalidiĝis / eksvalidiĝo | status vs label |
| payment | pago | |
| send / receive / pay | sendi / ricevi / pagi | |
| recipient / payee / sender | ricevonto / ricevanto / sendanto | |
| description | priskribo | catalog |
| label | etikedo | |
| channel | kanalo | |
| open / close a channel | malfermi / fermi kanalon | catalog "Fermi" |
| force-close | perforte fermi | noun: perforta fermo |
| cooperative close | kunlabora fermo | |
| delete channel | forigi kanalon | |
| channel backup | kanala savkopio | backup = savkopio |
| static channel backup | statika kanala savkopio | |
| capacity | kapacito | |
| liquidity | likvideco | |
| inbound / outbound | envena / elira | |
| can send / can receive | povas sendi / povas ricevi | |
| node / node id | nodo / nod-identigilo | |
| peer | kunulo | remote peer = fora kunulo |
| remote node | fora nodo | |
| counterparty | kontraŭpartio | |
| trampoline / trampoline routing | trampolino / trampolina enkursigo | |
| routing | enkursigo | |
| gossip | klaĉo | in prose: "loka enkursigo (klaĉo)"; the label `Gossip` (Network page, home chip) = "Reta mapo", its value line "reta mapo %1%" |
| network map / graph | reta mapo / reta grafeo | |
| swap | interŝanĝo | |
| submarine swap / reverse swap | submara interŝanĝo / inversa interŝanĝo | |
| swap provider | interŝanĝa provizanto | |
| preimage | antaŭbildo | |
| on-chain | surĉena / surĉene | adjective / adverb |
| server | servilo | |
| proxy | prokurilo | |
| network | reto | |
| connect / connected | konekti / konektita | |
| offline / online | senkonekta / konektita (be online = resti konektita) | |
| broadcast | dissendi | |
| sign / signed | subskribi / subskribita | |
| verify | kontroli | |
| sweep | balai | |
| freeze / unfreeze | frostigi / malfrostigi | buttons |
| frozen | frostigita | by the user |
| enabled / disabled | ŝaltita / malŝaltita | status |
| enable / disable | ŝalti / malŝalti | buttons |
| settings / preferences | agordoj | |
| plugin | kromprogramo | |
| log | protokolo | |
| crash report | kraŝraporto | |
| encrypt / decrypt | ĉifri / malĉifri | catalog |
| clear | vakigi | catalog |
| cancel | nuligi | catalog |
| delete | forigi | catalog |
| details | detaloj | catalog has "Detalo"; plural used here |
| error | eraro | catalog |
| copy / paste / share | kopii / alglui / kunhavigi | |
| scan | skani | QR code = QR-kodo |
| import / export | importi / eksporti | |
| wizard | asistanto | |
| two-factor authentication | dufaktora aŭtentigo | 2FA stays |
| message | mesaĝo | |
| history | historio | |
| On-chain (label/tag) | Surĉene | adverb as a standalone label; "surĉena" when agreeing with a noun |
| Total (label/section) | Entute | total fee/size = tuta honorario/grando |
| Ok (button) | Bone | |
| Max (button) | Maks. | Max Forward / Max Reverse (swap) = Maks. normala / Maks. inversa |
| hash | haketo | payment hash = pago-haketo |
| short channel ID | mallonga kanal-identigilo | transaction ID = transakcia identigilo |
| master public key / xpub | publika ĉefŝlosilo | master private key = privata ĉefŝlosilo |
| seed extension | etendo de la semo | |
| derivation path | derivada vojo | |
| script type | tipo de skripto | |
| technical properties | teknikaj ecoj | |
| More options (menu tooltip) | Pliaj opcioj | |
| Next / Back / Finish (wizard) | Sekva / Reen / Fini | |
| tap (to show) | tuŝeti | |
| clipboard | tondujo | |
| just-in-time channel | ĝustatempa kanalo | |
| withdraw (LNURL) | elpreni | withdrawal = elpreno |
| provider | provizanto | service provider = servoprovizanto |
| Nostr relay | Nostr-relajso | |
| proxy server | prokurila servilo | |
| Expired / Expires (row label) | Eksvalidiĝis / Eksvalidiĝos | |
| unspecified / not specified | ne specifita | |
| <no label> | <sen etikedo> | |
| tx input/output tags mine / swap / accounting / reserve / billing | mia / interŝanĝo / kontado / rezervo / fakturado | |
| Text size / As on the phone / %1 % (Settings › Appearance) | Grandeco de teksto / Kiel en la telefono / %1% | no space before %: "125%" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Etoso de piktogramoj / Sukcena fadeno / Plektita linio / Rubando / Plena silueto / Nova etoso ĉiutage | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Kunhavigi la plenan protokolan dosieron | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
