# Dutch (nl_NL) glossary

Source of the terms: Electrum's existing Dutch catalog (upstream `nl_NL/electrum.po`); where it has none or is
inconsistent, the usual term of Dutch wallet apps.

## Conventions

- **Address the user informally**: `je` / `jij` / `jouw` (the mobile/QML strings of the existing catalog use
  `je` throughout: "Je kunt versturen", "Voer je wachtwoord in", "Weet je het zeker?"). Never `u` / `uw` in new strings.
- **Buttons and menu actions**: infinitive, as the catalog does ("Annuleren", "Opslaan", "Kopiëren", "Delen",
  "Kanaal openen", "Kanaal sluiten", "Bevriezen", "Verbinden"). Titles and labels: a noun phrase. Tooltips of icon
  buttons: infinitive ("Tonen…", "Scannen").
- **Status after a colon** ("Proxy: enabled"): a lowercase past participle that fits any subject: `ingeschakeld`,
  `uitgeschakeld`, `verbonden`, `bevroren` (no article, no agreement in Dutch).
- **Never translated, Latin letters**: sat, sats, BTC, mBTC, msat, Electrum, Tor, LNURL, PSBT, BOLT11, xpub, SegWit,
  CPFP, RBF, Nostr, HTLC, SOCKS4/SOCKS5, BIP39/SLIP39, OTP, 2FA, Platurum (the app's name).
- **Lightning** stays `Lightning` (the catalog never translates it); "Lightning Network" = `Lightning-netwerk`.
- Compound words: Dutch writes compounds as one word or with a hyphen (`kanaalback-up`, `node-ID`,
  `Lightning-saldo`), not as two separate words.
- "Ok" stays `Ok`; "Sorry!" stays `Sorry!` (both as in the catalog).

## Terms

| English | Dutch | note |
|---|---|---|
| wallet | portemonnee | |
| wallet file | portemonneebestand | |
| watching-only / watch-only wallet | alleen-kijken-portemonnee | tag "Watch only" = `Alleen kijken` (catalog); subtitle "watch-only" = `alleen kijken` |
| seed | seed | catalog keeps "seed" |
| seed phrase | seedzin | |
| custom words (seed extension) | aangepaste woorden | catalog |
| passphrase | wachtzin | catalog |
| password | wachtwoord | |
| keystore | sleutelopslag | catalog |
| cosigner | medeondertekenaar | catalog |
| private key | privésleutel | catalog |
| master public key | publieke moedersleutel | catalog |
| pubkey | pubkey | catalog keeps it |
| channel | kanaal (pl. kanalen) | |
| channel backup | kanaalback-up | |
| static channel backups | statische kanaalback-ups | |
| open a channel | kanaal openen | button |
| close a channel | kanaal sluiten | |
| force-close (verb) | geforceerd sluiten | catalog |
| request a force close | verzoek tot geforceerd sluiten | catalog |
| node | node (pl. nodes) | catalog mostly uses "node" |
| node id | node-ID | catalog "Node-ID" |
| peer | peer (pl. peers) | NOT "peren" |
| channel peer / remote peer | kanaalpartner / wederpartij | catalog |
| trampoline | trampoline | |
| trampoline routing | trampolineroutering | |
| trampoline node | trampolinenode | |
| local routing (gossip) | lokale routering (gossip) | |
| gossip | gossip | in prose only; the label `Gossip` (Network page, home chip) = "Kaart van het netwerk" |
| network map / network graph | kaart van het netwerk / netwerkgraaf | NOT "netwerkkaart" (= network card); Network page: "kaart van het netwerk %1%"; the "map of the Lightning Network" = `kaart van het Lightning-netwerk` |
| route | route | "No route found" = `Geen route gevonden` |
| swap | swap | |
| Lightning Node ID / Lightning Channels | Lightning-knooppunt-ID / Lightning-kanalen | BR-478: a compound with a hyphen, as «Lightning-factuur» |
| Swap (button) | Wisselen | the button on the Channels tab that opens the swap (BR-478); the noun in sentences stays "swap" |
| submarine swap | submarine swap | catalog |
| swap provider | swapaanbieder | catalog "swap aanbieder" |
| swap server | swapserver | |
| funding transaction | stortingstransactie | catalog |
| preimage | preimage | catalog |
| fee | vergoeding | |
| fee rate | vergoedingstarief | catalog |
| mining fee | mijnvergoeding | catalog uses "Delfvergoeding"/"mijnvergoeding"; new strings `mijnvergoeding` |
| swap fees | swapkosten | catalog "Swap kosten" |
| bump fee | vergoeding verhogen | catalog |
| fee method FIXED / ETA / Mempool | VAST / ETA / Mempool | |
| invoice | factuur (pl. facturen) | |
| offer (BOLT12) | aanbod | BOLT12 offer (BR-631); «Lightning-aanbod», «Aanbod betalen»; singular only («aanbiedingen» reads as deals); not «offerte», not «factuur» |
| payment request | betaalverzoek | catalog |
| pending payment requests | openstaande betaalverzoeken | |
| payment | betaling | |
| recipient | ontvanger | |
| send / receive / pay | verzenden (versturen) / ontvangen / betalen | button "Send" = `Verzenden` |
| address | adres | |
| transaction | transactie | |
| tx (abbreviation) | tx | catalog |
| child transaction | kindtransactie | catalog |
| input / output | input / output | catalog "Inputs"/"Outputs" |
| change (coins) | wisselgeld | catalog |
| confirmation | bevestiging | |
| conf. (abbreviation) | bev. | |
| confirmed / unconfirmed | bevestigd / onbevestigd | |
| local (transaction) | lokaal | |
| frozen | bevroren | |
| Freeze / Unfreeze | Bevriezen / Vrijgeven | catalog |
| balance | saldo | |
| Lightning balance | Lightning-saldo | |
| on-chain | on-chain | catalog keeps it ("Onchain" label: `Onchain`) |
| capacity | capaciteit | |
| receive capacity | ontvangstcapaciteit | |
| liquidity | liquiditeit | |
| can send / can receive | kan versturen / kan ontvangen | catalog |
| amount | bedrag | |
| funds | geld / saldo | catalog uses both; "munten" avoided |
| server | server | |
| history server | geschiedenisserver | |
| proxy | proxy | |
| block | blok (pl. blokken) | |
| block headers | blokheaders | |
| fork detection | forkdetectie | |
| label | label | |
| settings / preferences | instellingen / voorkeuren | |
| enabled / disabled | ingeschakeld / uitgeschakeld | catalog |
| turn on / turn off | inschakelen / uitschakelen (aanzetten / uitzetten) | |
| broadcast (button) | Uitzenden | in sentences: `versturen` / `uitzenden` |
| sign | ondertekenen | catalog |
| fully signed | volledig ondertekend | catalog |
| sweep | leegvegen | catalog |
| import / export | importeren / exporteren | |
| backup | back-up | |
| plugin | plug-in | |
| third-party | van derden | |
| log / log file | log / logbestand | |
| crash report | crashrapport | |
| biometric authentication | biometrische authenticatie | catalog |
| unlock | ontgrendelen | |
| Scan QR code | QR-code scannen | |
| Scan (icon tooltip) | Scannen | |
| Connect / Connecting… | Verbinden / Verbinden… | |
| Done | Klaar | |
| Hide / Show | Verbergen / Tonen | |
| Details | Details | |
| More options | Meer opties | |
| Copied! | Gekopieerd! | catalog |
| Discard | Weggooien | |
| Allow | Toestaan | |
| Theme / Light / Dark | Thema / Licht / Donker | |
| Currency | Valuta | |
| Recent | Recent | |
| Offline | Offline | catalog |
| Timeout | Time-out | |
| relays (Nostr) | relays | catalog |
| OTP secret | OTP-geheim | |
| Text size / As on the phone / %1 % (Settings › Appearance) | Tekstgrootte / Zoals op de telefoon / %1% | no space before %: "125%" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Pictogramthema / Barnsteenstreng / Gevlochten lijn / Lint / Massief silhouet / Elke dag een nieuw thema | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Volledig logbestand delen | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
