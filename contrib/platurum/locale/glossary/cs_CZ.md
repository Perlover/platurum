# Czech (cs_CZ) glossary

Source of the terms: Electrum's existing Czech catalog (`electrum.po`, cs_CZ); where it has none, the usual term of
Czech wallet apps.

## Conventions

- **Address**: formal "vy" / "váš" (as the existing catalog does: "vaše peněženka", "Pokud ztratíte…", "restartujte").
  Never "ty". Imperatives in the 2nd person plural: "Zkuste to znovu", "Vyberte…", "Naskenujte…".
- **Buttons and menu items**: infinitive ("Otevřít kanál", "Navýšit poplatek", "Zmrazit", "Podepsat", "Uložit",
  "Připojit", "Skenovat"). Confirmation button: "Ok" (catalog).
- **Setting titles** (switches): infinitive phrase without a final period ("Aktualizovat graf sítě na pozadí").
- **Progress texts**: verbal noun ("Připojování…", "Načítání poskytovatelů swapu...", "Kontrola příjemce...").
- **Status after a colon** ("Proxy: enabled"): lower-case neuter participle/adverbial form that fits any subject:
  "povoleno", "zakázáno", "připojeno" (catalog: "enabled" = "povoleno", "disabled" = "zakázáno").
- **Never translated** (Latin letters as is): sat, sats, BTC, mBTC, msat, Lightning, Bitcoin, Electrum, Tor, LNURL,
  PSBT, BOLT11, xpub, SegWit, CPFP, RBF, Nostr, HTLC, TrustedCoin, Mempool, Gossip (in prose), Trampoline, Sweep, Proxy, Server,
  Port, Seed, Wi-Fi, OTP, 2FA, HD, HW. The catalog keeps "Lightning" in Latin letters ("síť Lightning",
  "Lightning kanál", "Lightning zůstatek").
- The app's name (Platurum, like Electrum) is treated as neuter: "Platurum se připojuje…, aby získalo…",
  "Platurum nedokázalo…". "In Platurum" = "v aplikaci Platurum".
- Quotation marks for UI names: „…“ (straight quotes from the source may be kept where the catalog keeps them).
- Plural forms (nplurals=3): form 0 = 1, form 1 = 2–4, form 2 = 0 and 5+ (genitive plural): 1 blok / 2 bloky / 5 bloků.
- Time spans from `delta_time_str` are used only inside "{} ago" = "před {}" (BR-228; not "{} v minulosti"), so they
  take the instrumental: "přibližně 1 minutou / 2 minutami / 5 minutami", "přibližně 1 hodinou", "více než 2 lety /
  5 lety", "méně než minutou". The future is one whole key per bucket (BR-213: "in about 1 hour" = "za přibližně
  1 hodinu", accusative after "za"), never "za {}" around these words.

## Terms

| English | Czech | note |
|---|---|---|
| wallet | peněženka | |
| wallet details | Podrobnosti peněženky | page title, catalog |
| wallet file | soubor peněženky | |
| watching-only / watch-only wallet | pouze pro prohlížení / peněženka pouze pro prohlížení | tag "Watch only" = "Pouze k prohlížení" |
| keystore | úložiště klíčů | catalog |
| cosigner / co-signer | spolupodepisovatel | catalog |
| seed | seed (pl. seedy) | catalog; "ze seedu" |
| seed phrase | seed fráze | catalog |
| passphrase | bezpečnostní fráze | catalog |
| password | heslo | |
| hardware wallet (HW) | hardwarová peněženka (HW) | tag stays "HW" |
| multisig wallet | peněženka s více podpisy | |
| 2FA / OTP secret | 2FA / tajný kód OTP | catalog |
| address | adresa | |
| address history | Historie adresy | |
| transaction | transakce (gen. pl. transakcí) | "tx" after a count = transakce / transakce / transakcí |
| transaction history | historie transakcí | |
| child transaction | podřízená transakce | catalog ("Cannot create child transaction") |
| funding transaction | transakce financování | catalog |
| confirmation | potvrzení (invariant) | short "conf." = "potvrz." |
| confirmed / unconfirmed | potvrzeno / nepotvrzeno | catalog |
| local (transaction) | lokální | catalog |
| balance | zůstatek | catalog |
| funds | prostředky | catalog |
| amount | částka | catalog |
| change (output) | drobné | catalog |
| fee | poplatek | |
| fee rate | sazba poplatku | catalog |
| mining fee | poplatek za těžbu | catalog |
| bump fee | Navýšit poplatek | catalog button |
| fee estimates | odhady poplatků | catalog |
| invoice | faktura | catalog |
| offer (BOLT12) | nabídka | BOLT12 offer (BR-631); «nabídka Lightning», «Zaplacení nabídky»; not «faktura» |
| payment request | žádost o platbu / platební požadavek | catalog |
| label (user note) | štítek | catalog |
| label (pseudonym in shared logs) | zástupné označení | not the user's label |
| description | popis | catalog |
| send / receive / pay | odeslat / přijmout / zaplatit | buttons: Odeslat / Přijmout / Zaplatit |
| recipient | příjemce | |
| can send / can receive | Může odeslat / Může přijmout | catalog |
| receive capacity | kapacita pro příjem | |
| capacity | kapacita | catalog |
| liquidity | likvidita | catalog |
| frozen | zmrazeno | catalog |
| Freeze / Unfreeze | Zmrazit / Uvolnit | buttons, catalog |
| enabled / disabled | povoleno / zakázáno | status after a colon |
| Enable / Disable | Povolit / Zakázat | buttons, catalog |
| broadcast | vyslat / odvysílat | catalog; noun "vysílání" |
| sign | podepsat | button: Podepsat |
| sweep | Sweep | catalog keeps "Sweep" / "Sweep..." |
| on-chain | on-chain | label "On-chain"; "[Onchain]" and "Onchain" as the catalog writes them; "On-chain only" = "Pouze on-chain" |
| Lightning Network | síť Lightning | catalog |
| network map / map of the Lightning Network | mapa sítě / mapa sítě Lightning | |
| network graph | graf sítě | catalog ("graf sítě Lightning") |
| channel | kanál (pl. kanály, gen. pl. kanálů) | |
| open channel (button) | Otevřít kanál | catalog |
| open channel (status mark) | otevřený kanál | catalog |
| close channel | Zavřít kanál | catalog |
| force-close (noun) | vynucené uzavření | catalog |
| force-close a channel | vynuceně uzavřít kanál | catalog |
| request force-close | Vyžádat vynucené uzavření | catalog |
| channel backup | záloha kanálu (pl. zálohy kanálů) | catalog |
| static channel backup | statická záloha kanálu | catalog |
| node | uzel (pl. uzly, gen. pl. uzlů) | |
| node id | ID uzlu | catalog |
| node name / alias | název uzlu | |
| peer / remote peer | peer / vzdálený peer | catalog |
| channel peers | Peeři kanálu | catalog |
| trampoline | trampoline | catalog keeps it |
| trampoline routing | směrování trampoline | catalog |
| trampoline node | uzel trampoline | |
| local routing (gossip) | lokální směrování (gossip) | |
| gossip | Gossip | the term in prose ("lokální směrování (gossip)"); the label `Gossip` (Network page, home chip) = "Mapa sítě", its value line "mapa sítě %1%" |
| route | trasa | |
| swap | swap (gen. swapu) | catalog |
| Share (button) | Sdílet | BR-478: Electrum's context-free "Share" is the SLIP39 share «Podíl»; the button of the share windows says «Sdílet» |
| Swap (button) | Vyměnit | the button on the Channels tab that opens the swap (BR-478); the noun in sentences stays "swap" |
| submarine swap | submarine swap | catalog |
| swap provider | poskytovatel swapu | catalog |
| preimage | předobraz | catalog |
| server / history server | server / server historie | catalog |
| server is lagging | Server zaostává | catalog |
| fork detection | detekce forků | catalog |
| block header | hlavička bloku | catalog |
| block | blok (pl. bloky, gen. pl. bloků) | |
| proxy | proxy | |
| settings / preferences | Nastavení | catalog |
| theme: System / Light / Dark | Motiv: Systém / Světlý / Tmavý | |
| currency | Měna | |
| amounts (section) | Částky | |
| More (section) | Další | |
| More options (overflow menu) | Další možnosti | |
| log / log file | log / soubor logu | catalog "Zobrazit log" |
| crash report | hlášení o pádu | |
| scan / scan QR code | Skenovat / Naskenovat QR kód | catalog |
| connect / connecting… | Připojit / Připojování… | |
| copied! | Zkopírováno! | catalog |
| clipboard | schránka | catalog |
| done | Hotovo | |
| hide / show | Skrýt / Zobrazit | catalog |
| open / discard | Otevřít / Zahodit | |
| keep (radio choice) | Ponechat | |
| allow | Povolit | |
| recent (home list title) | Nedávné | |
| forwarding (forwarded payment) | Přeposlání | catalog leaves "Forwarding" in English |
| Downloads (Android folder) | Stažené soubory | |
| word (seed keyboard key) | slovo | |
| about ... | O aplikaci ... | "About Platurum" = "O aplikaci Platurum" |
| Text size / As on the phone / %1 % (Settings › Appearance) | Velikost textu / Jako v telefonu / %1 % | no-break space (U+00A0) before %: "125 %" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Motiv ikon / Jantarový pramen / Pletená linka / Stuha / Plná silueta / Každý den nový motiv | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Sdílet úplný soubor logu | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
| Lightning Invoice (title) | Faktura Lightning | BR-478: as the catalog's sentences («faktura Lightning»), not «Lightning Faktura» |
