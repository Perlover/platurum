# German (de_DE) glossary

Source of the terms: Electrum's existing German catalog (`electrum.po`, de_DE); where it has none, the usual term of
German wallet apps.

## Conventions

- **Address**: formal "Sie" / "Ihr" (as the existing catalog does almost everywhere). Never "du".
- **Buttons and menu items**: infinitive ("Kanal öffnen", "Gebühr erhöhen", "Speichern", "Verbinden", "Scannen").
  Short confirmation button: "OK".
- **Setting titles** (switches): infinitive phrase without a final period ("Netzwerkgraph im Hintergrund aktualisieren").
- **Progress texts**: passive with "wird" ("Log wird gesammelt...", "Empfänger wird geprüft...") or the catalog's
  short form for tight buttons ("Verbinde…").
- **Status after a colon** ("Proxy: enabled"): lower-case predicative adjective/participle that fits any subject:
  "aktiviert", "deaktiviert", "verbunden". No article, no ending.
- **Never translated** (Latin letters as is): sat, sats, BTC, mBTC, msat, Lightning, Bitcoin, Electrum, Tor, LNURL,
  PSBT, BOLT11, xpub, SegWit, CPFP, RBF, Nostr, HTLC, TrustedCoin, Mempool, Seed, Coins, Proxy, Server, Port, Backup.
- Wi-Fi = "WLAN". Quotation marks for UI names: „…“.
- Time spans from `delta_time_str` ("about {} days", "over {} years") are always used after "vor {}" / "in {}",
  so the plural forms take the dative: "ungefähr {} Tagen", "über {} Jahren".
- Swap: the catalog's label "Swap" is "Tausch", but in sentences and compounds it writes "Swap" ("Swap-Anbieter",
  "Swap-Betrag", "Swap-Gebühren"); this glossary follows the sentences.
- Gossip: the label `Gossip` (Network page row, home screen chip) names what it shows — "Karte des Netzwerks"
  (BR-196: not "Gerüchte" = rumours, not "Netzwerkkarte" = a network card); in sentences it keeps "Gossip"
  ("lokales Routing (Gossip)").

## Terms

| English | German | note |
|---|---|---|
| wallet | Geldbörse | catalog; compounds: Geldbörsen-Datei, Geldbörsentyp |
| wallet details | Geldbörse Details | page title as in the catalog |
| watching-only / watch-only wallet | nur beobachten / Watch-Only Geldbörse | tag "Watch only" = "Nur beobachten" |
| keystore | Schlüsselspeicher | |
| cosigner / co-signer | Mitsignierer | |
| seed | Seed | der Seed |
| seed phrase | Seed-Phrase | |
| passphrase | Passphrase | |
| password | Passwort | |
| hardware wallet (HW) | Hardware-Geldbörse (HW) | tag stays "HW" |
| 2FA / two-factor authentication | 2FA / Zwei-Faktor-Authentifizierung | |
| OTP secret | OTP-Geheimnis | |
| address | Adresse | |
| address history | Adressverlauf | |
| transaction | Transaktion | short "tx" in a row = "Transaktion/Transaktionen" |
| transaction history | Transaktionsverlauf | |
| child transaction | Child-Transaktion | catalog |
| funding transaction | Finanzierungstransaktion | catalog |
| confirmation | Bestätigung | short "conf." = "Bestät." |
| confirmed / unconfirmed | bestätigt / unbestätigt | |
| local (transaction) | lokal | |
| balance | Guthaben | |
| funds | Guthaben / Mittel | |
| amount | Betrag | |
| change (output) | Wechselgeld | |
| fee | Gebühr | |
| fee rate | Gebührensatz | catalog ("Feerate" = Gebührenrate) |
| bump fee | Gebühr erhöhen | |
| fee estimates | Gebührenschätzungen | |
| invoice | Rechnung | |
| offer (BOLT12) | Angebot | BOLT12 offer (BR-631); «Lightning-Angebot», «BOLT12-Angebote», «Angebot bezahlen»; not «Rechnung» |
| Lightning invoice (title) | Lightning-Rechnung | BR-478: a hyphenated compound, as «Lightning-Kanäle» |
| payment request | Zahlungsaufforderung | |
| request | Anfrage | |
| label (user note) | Beschreibung | "<no label>" = "<keine Beschreibung>" |
| label (pseudonym in shared logs) | Kennung | not the user's label |
| send / receive / pay | senden / empfangen / bezahlen | button: Senden / Empfangen / Bezahlen |
| can send / can receive | Kann senden / Kann erhalten | catalog |
| receive capacity | Empfangskapazität | |
| capacity | Kapazität | |
| liquidity | Liquidität | |
| frozen | eingefroren | catalog column "Frozen" = "Deaktiviert" |
| Freeze / Unfreeze | Sperren / Freigeben | buttons, catalog |
| enabled / disabled | aktiviert / deaktiviert | status after a colon, lower case |
| broadcast | übertragen | button: Übertragen |
| sign | signieren | button: Signieren |
| sweep | entleeren | button: Entleeren / "Sweep..." = "Entleeren..." |
| on-chain | On-Chain | "[Onchain]" = "[On-Chain]"; "On-chain only" = "Nur On-Chain" |
| Lightning Network | Lightning-Netzwerk | |
| network map / map of the Lightning Network | Karte des Netzwerks / Karte des Lightning-Netzwerks | NOT "Netzwerkkarte" (= network card); Network page: "Karte des Netzwerks %1 %" |
| network graph | Netzwerkgraph | |
| channel | Kanal (pl. Kanäle) | |
| open channel | Kanal öffnen | |
| close channel | Kanal schließen | |
| force-close (noun) | Zwangsschließung | |
| force-close a channel | Kanal zwangsweise schließen | |
| request force-close | Zwangsschließung anfordern | |
| channel backup | Kanal-Backup | |
| static channel backup | statisches Kanal-Backup | |
| initiator | Initiator | |
| node | Knoten | |
| node id | Knoten-ID | |
| node name / alias | Knotenname | |
| peer / remote peer | Peer / Remote-Peer | |
| channel peers | Kanal-Peers | |
| trampoline | Trampolin | |
| trampoline routing | Trampolin-Routing | |
| trampoline node | Trampolin-Knoten | |
| local routing (gossip) | lokales Routing (Gossip) | |
| gossip (label) | Karte des Netzwerks | the label `Gossip` (Network page, home chip); NOT "Gerüchte" (= rumours) |
| route | Route | |
| swap | Swap | catalog label "Tausch" |
| submarine swap | Submarine-Swap | catalog "Submarine-Tausch" |
| Submarine Payments | Submarine Payments | catalog keeps the English name |
| swap provider | Swap-Anbieter | |
| preimage | Pre-Image | |
| server / history server | Server / History-Server | |
| server is lagging | Server hängt hinterher | |
| fork detection | Fork-Erkennung | |
| block header | Block-Header | |
| block | Block (pl. Blöcke, dat. Blöcken) | |
| proxy | Proxy | |
| settings / preferences | Einstellungen | |
| theme: System / Light / Dark | Design: System / Hell / Dunkel | |
| currency | Währung | |
| amounts (section) | Beträge | |
| More (section) | Weiteres | |
| More options (overflow menu) | Weitere Optionen | |
| plugin | Erweiterung | catalog "Plugins" = "Erweiterungen" |
| log / log file | Log / Logdatei | |
| crash report | Absturzbericht | |
| scan / scan QR code | Scannen / QR-Code scannen | |
| connect / connecting… | Verbinden / Verbinde… | |
| copied! | Kopiert! | |
| done | Fertig | |
| hide / show | Ausblenden / Anzeigen | |
| open / discard | Öffnen / Verwerfen | |
| allow | Erlauben | |
| recent (home list title) | Zuletzt | |
| Fatal (header before a message) | Schwerwiegend | pairs with "Warning" = "Achtung" |
| about ... | Über ... | "About Electrum" = "Über Electrum" |
| word (seed keyboard key) | Wort | |
| Text size / As on the phone / %1 % (Settings › Appearance) | Textgröße / Wie auf dem Telefon / %1 % | no-break space (U+00A0) before %: "125 %" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Symboldesign / Bernsteinstrang / Geflochtene Linie / Band / Flächige Silhouette / Jeden Tag ein neues Design | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Vollständige Logdatei teilen | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
