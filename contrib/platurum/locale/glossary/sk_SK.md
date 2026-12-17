# Slovak (sk_SK) glossary

Source of the terms: Electrum's existing Slovak catalog (`electrum.po`, sk_SK); where it has none, the usual term of
Slovak wallet apps.

## Conventions

- **Address**: formal "vy" / "váš" (as the catalog does: "vaša peňaženka", "Ak stratíte…", "Zadajte…",
  "Ste si istý/á, že chcete…"). Never "ty". Imperatives in the 2nd person plural: "Skúste to znova", "Vyberte…",
  "Naskenujte…". New strings prefer "Naozaj chcete…?" over the gendered "Ste si istý/á".
- **Buttons and menu items**: infinitive ("Otvoriť kanál", "Navýšiť poplatok", "Zmraziť", "Uvoľniť", "Podpísať",
  "Zverejniť", "Uložiť", "Odoslať", "Prijať"). Confirmation button: "OK" (catalog).
- **Setting titles** (switches): infinitive phrase without a final period ("Aktualizovať graf siete na pozadí").
- **Progress texts**: reflexive passive as the catalog ("Otvára sa kanál...", "Pripravuje sa transakcia...",
  "Vysiela sa transakcia...", "Synchronizuje sa..."); the source's "..." or "…" is kept as is.
- **Status after a colon** ("Proxy: enabled"): lower-case neuter that fits any subject: "zapnuté", "vypnuté",
  "pripojené" (catalog: "Enabled" = "Zapnuté", "Disabled" = "Vypnuté", "proxy enabled" = "proxy zapnuté").
- **Never translated** (Latin letters as is): sat, sats, BTC, mBTC, msat, Lightning, Bitcoin, Electrum, Tor, LNURL,
  PSBT, BOLT11, xpub, SegWit, CPFP, RBF, Nostr, HTLC, SCID, TrustedCoin, Mempool, Proxy, Server, Seed, Wi-Fi.
  The catalog keeps "Lightning" in Latin letters ("Sieť Lightning", "Platba Lightning", "Lightning kanály");
  new strings put it after the noun: "kanál Lightning", "faktúra Lightning", "zostatok Lightning".
- The app's name (Platurum) stays as is; where a verb needs a gender, "aplikácia Platurum" (feminine) is used.
  Electrum is masculine, as in the catalog ("Electrum nedokázal…").
- Quotation marks for UI names: „…“ (catalog: „Príjemca“, „Ďalej“).
- Plural forms (nplurals=3): form 0 = 1, form 1 = 2–4, form 2 = 0 and 5+ (genitive plural):
  1 blok / 2 bloky / 5 blokov; 1 potvrdenie / 2 potvrdenia / 5 potvrdení; 1 uzol / 2 uzly / 5 uzlov.
- Time spans from `delta_time_str` are used ONLY inside "{} ago" = "pred {}" (the future has its own keys since
  BR-213), so they take the instrumental (BR-444, as cs in BR-228; "{} dozadu" was a colloquial calque):
  "pred približne 1 minútou / 2 minútami / 5 minútami", "pred približne 1 hodinou", "pred viac ako 2 rokmi",
  "pred menej ako minútou".

## Terms

| English | Slovak | note |
|---|---|---|
| wallet | peňaženka | catalog |
| wallet details | Podrobnosti peňaženky | page title |
| wallet file | súbor peňaženky | catalog |
| watching-only wallet | peňaženka iba na sledovanie | catalog ("Watch-only wallet") |
| keystore | úložisko kľúčov | catalog |
| cosigner | spolupodpisovateľ | catalog |
| multisig wallet | viacpodpisová peňaženka | catalog |
| hardware device | hardvérové zariadenie | catalog |
| seed | seed (gen. seedu) | catalog |
| seed phrase | seedová fráza | catalog |
| passphrase | prístupová fráza | catalog |
| password | heslo | catalog |
| master public key | hlavný verejný kľúč | catalog |
| private key | súkromný kľúč | catalog |
| derivation path | derivačná cesta | catalog |
| script type | typ skriptu | catalog |
| address | adresa | catalog |
| change (output) | výdavok | catalog; "change address" = "adresa pre výdavok" |
| receive address | prijímacia adresa | |
| coin / coins | minca / mince | catalog |
| label | menovka | catalog |
| transaction | transakcia (gen. pl. transakcií) | catalog; "tx" after a count = transakcia/transakcie/transakcií |
| transaction ID | ID transakcie | catalog |
| input / output | vstup / výstup | catalog |
| local (transaction) | miestna | catalog "Local" = "Miestne" |
| block | blok (1 blok, 2 bloky, 5 blokov) | |
| block height | výška bloku | catalog |
| confirmation | potvrdenie | catalog |
| unconfirmed | nepotvrdené | catalog |
| unmatured | nedozreté | coinbase not yet spendable |
| frozen | zmrazené | catalog "Address is frozen" = "Adresa je zmrazená" |
| Freeze / Unfreeze | Zmraziť / Uvoľniť | catalog |
| balance | zostatok | catalog |
| amount | suma | catalog |
| fee | poplatok | catalog |
| fee rate / feerate | sadzba poplatku | catalog |
| mining fee | ťažobný poplatok | catalog |
| relay fee | prenosový poplatok | catalog |
| bump fee / increase fee | Navýšiť poplatok | catalog |
| CPFP (child pays for parent) | Dieťa platí za rodiča | catalog |
| parent / child transaction | rodičovská / detská transakcia | catalog |
| sign | Podpísať | catalog |
| broadcast (button) | Zverejniť | catalog |
| broadcast (in prose) | odvysielať / vysielanie | catalog ("Vysiela sa transakcia...") |
| sweep | zmiesť | catalog ("Sweep" = "Zmiesť", "Sweep private keys" = "Vymiesť súkromné kľúče") |
| mempool | mempool (gen. mempoolu) | catalog |
| on-chain / onchain | on-chain | kept; "on-chain prostriedky" |
| Lightning | Lightning | catalog, Latin letters |
| Lightning Network | sieť Lightning | catalog |
| network map / graph | mapa siete / graf siete | catalog "graf siete Lightning" |
| channel | kanál (gen. kanála) | catalog |
| open a channel | otvoriť kanál | catalog |
| close a channel | zatvoriť kanál | catalog |
| force-close | vynútené zatvorenie; Vynútiť zatvorenie | catalog |
| request force-close | Vyžiadať vynútené zatvorenie | |
| cooperative close | kooperatívne zatvorenie | |
| channel backup | záloha kanála | catalog |
| static backup | statická záloha | |
| funding transaction | financujúca transakcia | catalog once "dobíjacia"; "financujúca" is exact (catalog "Funded" = "Financované") |
| claim transaction | nárokovacia transakcia | |
| refund transaction | transakcia vrátenia | |
| commitment transaction | záväzková transakcia | catalog |
| capacity | kapacita | catalog |
| liquidity | likvidita | |
| can send / can receive | Môže odosielať / Môže prijímať | catalog "Can send" |
| you can send / you can receive | Môžete odoslať / Môžete prijať | |
| node | uzol (pl. uzly) | catalog "Nodes" = "Uzly" |
| node ID | ID uzla | catalog |
| remote node | vzdialený uzol | catalog |
| peer | partner | catalog ("Connected to {} peers") |
| gossip | gossip | in prose the term is kept: "lokálne smerovanie (gossip)"; the label `Gossip` (Network page, home chip) = "Mapa siete", its value line "mapa siete %1%" — NOT the catalog's "Klebety" (= gossip-talk) |
| trampoline routing | trampolínové smerovanie | |
| trampoline node | trampolínový uzol | |
| routing hints | smerovacie nápovedy | |
| HTLC | HTLC (kontrakty HTLC) | catalog |
| preimage | predobraz | catalog "Predobraz - Preimage" |
| payment hash | haš platby | catalog |
| invoice | faktúra | catalog |
| offer (BOLT12) | ponuka | BOLT12 offer (BR-631); «ponuka Lightning», «Zaplatenie ponuky»; not «faktúra» |
| payment request | žiadosť o platbu | catalog |
| request (receive) | žiadosť | catalog |
| swap | swap (gen. swapu) | |
| Swap (button) | Vymeniť | the button on the Channels tab that opens the swap (BR-478); the noun in sentences stays "swap" |
| submarine swap | submarine swap | |
| Submarine Payments | Submarine platby | |
| swap provider | poskytovateľ swapu | |
| Nostr relay | relé Nostr | |
| withdraw (LNURL) | výber; Vybrať | catalog "Amount withdrawn" = "Suma vybraná" |
| server | server | catalog |
| history server | server histórie | |
| auto-connect | Automatické pripojenie | |
| proxy | proxy | catalog |
| connected / disconnected | pripojené / odpojené | catalog |
| offline | offline | catalog |
| lagging (server) | zaostáva | catalog |
| settings | Nastavenia | catalog |
| preferences | Predvoľby | catalog |
| enabled / disabled | zapnuté / vypnuté | catalog |
| plugin | doplnok | catalog "&Plugins" = "&Doplnky" |
| dust | prach (dust) | catalog |
| share (SLIP-39) | podiel | catalog |
| account (BIP39) | účet | catalog |
| locktime | locktime | |
| outpoint | outpoint | |
| technical properties | Technické vlastnosti | |
| backup | záloha | catalog |
| log | denník | catalog "View log" = "Zobraziť denník" |
| crash report | hlásenie o zlyhaní | catalog |
| Paste (button) | Prilepiť | catalog "&Paste"; in prose "vložiť adresu" |
| Ok / OK | OK | catalog |
| Copied! | Skopírované! | |
| Share | Zdieľať | |
| Scan QR code | Naskenovať QR kód (button/title); "Scan a …" hint = "Naskenujte …" | |
| Trampoline (label/tag) | Trampolína | |
| Fee rate / Feerate / Rate (fee picker) | Sadzba poplatku / Sadzba | |
| Manual (fee method) | Ručne | |
| Total (fee picker) | Spolu | |
| Historic rates | Historické kurzy | fiat exchange rates |
| Fiat Currency | Fiat mena | catalog |
| biometric authentication | biometrické overenie | |
| password strength Weak/Medium/Strong/Very Strong | Slabé / Stredné / Silné / Veľmi silné | neuter (heslo) |
| sweep transaction | transakcia zmietnutia | app catalog |
| just-in-time channel | kanál just-in-time | |
| custom word(s) | vlastné slovo (slová) | catalog "vlastné slová" |
| master private key | hlavný súkromný kľúč | |
| connect string | reťazec pripojenia | app catalog |
| OTP secret / Authenticator secret | tajný kľúč OTP / tajný kľúč Authenticatora | |
| Discard / Keep / Disable | Zahodiť / Ponechať / Vypnúť | |
| address tags mine / accounting / reserve / billing | moja / účtovná / rezervná / fakturačná | agree with "adresa" |
| legacy / wrapped / native segwit | starší / zabalený / natívny segwit | script types |
| Text size / As on the phone / %1 % (Settings › Appearance) | Veľkosť textu / Ako v telefóne / %1 % | no-break space (U+00A0) before %: "125 %" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Téma ikon / Jantárový prameň / Pletená línia / Stuha / Plná silueta / Každý deň nová téma | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Zdieľať úplný súbor denníka | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
