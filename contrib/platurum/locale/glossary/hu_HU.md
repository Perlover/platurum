# Hungarian (hu_HU) glossary

Source of the terms: Electrum's existing Hungarian catalog (`electrum.po`, hu_HU); where it has none, the usual term of
Hungarian wallet apps.

## Conventions

- **Address**: informal "te" (tegezés), as the existing catalog does everywhere ("Add meg", "Írd be", "Folytatod?",
  "a tárcád"). Never "Ön" / "Kérjük, adja meg".
- **Buttons and menu items**: action noun (-ás/-és) or "X + possessive verbal noun", as the catalog does: "Küldés",
  "Fogadás", "Mentés", "Törlés", "Beolvasás", "Csatorna létrehozása", "QR-kód beolvasása", "Tranzakciós díj
  megemelése". Short confirmation: "OK". With "..." the same form plus "..." ("Aláírás...", "Begyűjtés...").
- **Setting titles** (switches): noun phrase without a final period ("A hálózati gráf frissítése a háttérben").
- **Progress texts**: noun + "..." ("Napló összegyűjtése...", "Címzett ellenőrzése...").
- **Status after a colon** ("Proxy: enabled"): adverbial participle, lower case, fits any subject: "bekapcsolva",
  "kikapcsolva", "csatlakozva", "befagyasztva", "eltávolítva".
- **Numbers and nouns**: after a number the noun stays singular ("5 blokk", "3 csatorna"), so both plural forms
  usually read the same; only demonstratives may differ.
- **Article before a placeholder**: "a(z) {}" when the word after it is unknown; better rephrase so no article stands
  before the placeholder ("{} használata esetén").
- Time spans from `delta_time_str` are glued into "{} ezelőtt" ("ago") and "{} múlva" ("in"), so they stay in the
  nominative: "körülbelül {} perc", "több mint {} év".
- **Never translated** (Latin letters as is): sat, sats, BTC, mBTC, msat, Lightning, Bitcoin, Electrum, Tor, LNURL,
  PSBT, BOLT11, BOLT-08, xpub, SegWit, CPFP, RBF, Nostr, HTLC (pl. HTLC-k), TrustedCoin, Trustedcoin, Mempool,
  Proxy, Port, Preimage, Trampoline (as label), SOCKS4, SOCKS5, BIP39, SLIP39, OTP, Google Authenticator, Wi-Fi.
  Lightning is not translated by the catalog ("Lightning csatorna", "Lightning egyenleg").
- Plugin names keep their English names: Nostr Wallet Connect, Nostr Cosigner.
- Quotation marks for UI names: „…”.
- "Wallet" as a title is "Pénztárca" in the catalog, but in sentences and compounds it writes "tárca" ("tárcafájl",
  "a tárcád"); this glossary follows the sentences.

## Terms

| English | Hungarian | note |
|---|---|---|
| wallet | tárca | catalog; title "Wallet" = "Pénztárca" |
| wallet file | tárcafájl | |
| wallet details | Tárca adatai | page title, catalog |
| watching-only / watch-only wallet | figyelő-tárca | tag "Watch only" / "watch-only" = "Csak figyelő" / "csak figyelő" |
| keystore | kulcstár | catalog |
| cosigner / co-signer | társaláíró | catalog |
| multisig wallet | társ-aláírós tárca | catalog |
| seed | mag | catalog |
| seed phrase / seed words | magszavak | catalog "mag szavak" |
| extend seed with custom words | mag meghosszabbítása saját szavakkal | catalog |
| custom word(s) | saját szavak | |
| passphrase | kulcsszöveg | catalog |
| password | jelszó | |
| private key | titkos kulcs | catalog |
| public key / pubkey | nyilvános kulcs | |
| address | cím | |
| address history | Cím előzményei | |
| transaction | tranzakció | short "tx" after a count = "tranzakció" |
| transaction history | tranzakciós előzmények | |
| child transaction | másodlagos tranzakció | catalog |
| funding transaction | finanszírozó tranzakció | catalog |
| funding output | finanszírozó kimenet | |
| claim transaction | igénylő tranzakció | catalog |
| commitment transaction | kötelezettségvállalási tranzakció | |
| confirmation | megerősítés | short "conf." = "megerős." |
| confirmed / unconfirmed | megerősített / nem megerősített | catalog |
| local (transaction) | helyi | catalog |
| balance | egyenleg | |
| funds | pénz / összeg | catalog "a pénzed", "összegek" |
| amount | összeg | |
| change (output) | visszajáró | catalog |
| fee | díj / tranzakciós díj | catalog "Fee" = "Tranzakciós díj" |
| mining fee | bányászati díj | catalog label "Bányászat díja" |
| fee rate / feerate | egységdíj | catalog |
| fee estimates | díjbecslések | |
| bump fee | tranzakciós díj megemelése | catalog; menu "Bump fee..." = "Díj megemelése..." |
| cancel transaction | tranzakció törlése | catalog |
| ETA (fee method) | Becsült idő | catalog |
| Manual (fee method) | Kézi | |
| FIXED (fee method) | RÖGZÍTETT | |
| invoice | fizetési kérelem | catalog (mostly) |
| offer (BOLT12) | ajánlat | BOLT12 offer (BR-631); «Lightning ajánlat», «Ajánlat fizetése»; not «fizetési kérelem» (invoice) |
| payment request | fizetési kérelem | catalog |
| label (user note) | címke | catalog |
| label (pseudonym in shared logs) | jelölés | not the user's label |
| send / receive / pay | küldés / fogadás / fizetés | buttons: Küldés / Fogadás / Fizetés |
| can send / can receive | Küldhet / Fogadhat | catalog |
| recipient | címzett | |
| payee | kedvezményezett | |
| capacity | kapacitás | |
| receive capacity | fogadási kapacitás | |
| liquidity / incoming liquidity | likviditás / bejövő likviditás | catalog "Lightning likviditás" |
| frozen | befagyasztott / befagyasztva | catalog |
| Freeze / Unfreeze | Fagyasztás / Kiolvasztás | buttons, catalog |
| enabled / disabled | bekapcsolva / kikapcsolva | status after a colon |
| enable / disable | bekapcsolás / letiltás | buttons, catalog |
| broadcast | kiküldés / kiküld | catalog button "Kiküldés" |
| sign | aláírás / aláír | catalog button "Aláírás" |
| sweep | begyűjtés / begyűjt | catalog button "Begyűjtés" |
| on-chain | blokkláncon / blokkláncos | catalog label "Blokkláncon"; "[Onchain]" = "[Blokkláncon]"; "On-chain only" = "Csak blokkláncon" |
| Lightning Network | Lightning hálózat | |
| map of the Lightning Network / network map | a Lightning hálózat térképe / hálózati térkép | |
| network graph | hálózati gráf | |
| channel | csatorna | |
| open channel | csatorna létrehozása / csatornát nyit | catalog button "Csatorna létrehozása" |
| close channel | csatorna lezárása | catalog |
| force-close (noun) | kényszerített lezárás | catalog |
| force-close a channel | kényszerítetten lezárja a csatornát | catalog |
| request force-close | kényszerített lezárás kérelmezése | catalog |
| channel backup | csatorna biztonsági mentés | catalog |
| static channel backup | statikus csatorna biztonsági mentés | catalog |
| just-in-time channel | igény szerinti csatorna | |
| channel counterparty | csatornapartner | |
| node | csomópont | catalog |
| node id | csomópont azonosító | catalog |
| node name / alias | csomópont neve | |
| peer / remote peer | partner / távoli partner | catalog |
| trampoline | trampoline | catalog keeps it |
| trampoline routing | trampoline útvonalválasztás | catalog |
| trampoline node | trampoline csomópont | |
| local routing (gossip) | helyi útvonalválasztás (gossip) | |
| gossip (label) | Hálózati térkép | the label `Gossip` (Network page, home chip), its value line "hálózati térkép %1%"; NOT the catalog's "Gossip adatok"; in sentences "gossip" |
| route | útvonal | |
| swap | csere / csereügylet | catalog label "Csere" |
| submarine swap | submarine csere | catalog "Submarine csereügylet" |
| reverse submarine swap | fordított submarine csere | |
| Submarine Payments | Submarine fizetések | |
| swap provider | csereügylet-szolgáltató | catalog "csereügylet szolgáltató" |
| swap server | csereügylet szerver | catalog |
| swap fees | csereügyleti díjak | |
| preimage | preimage | catalog label "Preimage" |
| server / history server | szerver / előzményszerver | |
| server is lagging | a szerver le van maradva | catalog |
| auto-connect | automatikus csatlakozás | |
| fork / fork detection | elágazás / elágazások felismerése | |
| block header | blokkfejléc | |
| block | blokk | "{} blokkon belül", "{} blokk után" |
| dust limit | maradványkorlát | catalog "maradvány korlát" |
| reserve | tartalék | catalog |
| proxy | Proxy | |
| Nostr relay | Nostr továbbító | catalog |
| settings / preferences | beállítások | catalog |
| theme: System / Light / Dark | Téma: Rendszer / Világos / Sötét | |
| currency | pénznem | |
| amounts (section) | Összegek | |
| More (section) | Egyéb | |
| More options (overflow menu) | További lehetőségek | |
| plugin | bővítmény | catalog |
| third-party | harmadik féltől származó | |
| log / log file | napló / naplófájl | |
| crash report | hibajelentés | |
| biometric authentication | biometrikus hitelesítés | |
| authentication | hitelesítés | |
| scan / scan QR code | Beolvasás / QR-kód beolvasása | catalog |
| connect / connecting… | Csatlakozás / Csatlakozik… | |
| connection mode | csatlakozási mód | |
| copied! | Lemásolva! | catalog |
| done | Kész | |
| hide / show | Elrejtés / Megjelenítés | catalog "Show" = "Megjelenítés" |
| open / discard | Megnyitás / Elvetés | |
| remove / delete | Eltávolítás / Törlés | |
| allow | Engedélyezés | |
| recent (home list title) | Legutóbbiak | |
| about ... | ... névjegye | catalog "About" = "Névjegy" |
| word (seed keyboard key) | szó | |
| withdraw (LNURL) | kivét | "LNURL Withdraw request" = "LNURL kivételi kérelem" |
| mine / accounting / billing (address tags) | saját / elszámolás / számlázás | catalog "Billing" = "Számlázás" |
| terms of use | felhasználási feltételek | |
| OTP secret | OTP titok | |
| Warning: | Figyelem: | catalog "Warning" = "Figyelem" |
| Text size / As on the phone / %1 % (Settings › Appearance) | Szövegméret / Mint a telefonon / %1% | no space before %: "125%" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Ikontéma / Borostyán szál / Fonott vonal / Szalag / Tömör sziluett / Minden nap új téma | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Teljes naplófájl megosztása | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
