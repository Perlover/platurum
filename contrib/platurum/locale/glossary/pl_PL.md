# Polish (pl_PL) glossary

Source of the terms: Electrum's existing Polish catalog (`electrum.po`, pl_PL); where it has none, the usual term of
Polish wallet apps.

## Conventions

- **Address**: informal "ty", as the existing catalog does ("Nie wpisuj tutaj…", "Jeżeli zgubisz swoje ziarno…",
  "Masz %1 otwarty kanał", "Twoje etykiety…"). Possessives lower-case inside a sentence ("twój portfel").
  Polite "Proszę …" only where the catalog has it ("Proszę czekać…").
- **Buttons and menu items**: imperative, 2nd person singular ("Zapłać", "Wyślij", "Odbierz", "Kopiuj", "Usuń",
  "Zapisz", "Zamroź", "Podpisz", "Transmituj", "Podbij prowizję", "Otwórz kanał"). Confirmation button: "OK".
- **Setting titles** (switches): imperative or noun phrase without a final period, as in the catalog
  ("Używaj adresów reszty", "Automatycznie sprawdzaj dostępne aktualizacje").
- **Page and dialog titles, labels**: noun phrase ("Szczegóły adresu", "Saldo portfela", "Stawka prowizji").
- **Progress texts**: verbal noun + the source's ellipsis ("Synchronizowanie...", "Podpisywanie transakcji...").
- **Status after a colon** ("Proxy: enabled"): lower-case neuter form that fits any subject: "włączone",
  "wyłączone", "połączono", "brak". Stand-alone statuses of a transaction are feminine (transakcja): "Lokalna",
  "Niepotwierdzona", "Podpisana"; statuses of invoices/requests are neuter as in the catalog: "Zapłacone", "Wygasło".
- **Never translated** (Latin letters as is): sat, sats, BTC, mBTC, msat, Bitcoin, Electrum, Tor, LNURL, PSBT,
  BOLT11, xpub, SegWit, CPFP, RBF, Nostr, HTLC, TrustedCoin, Mempool, Wi-Fi, PIN, 2FA, SCID. **Lightning stays in
  Latin letters** (the catalog has no own term): "sieć Lightning", "kanał Lightning", "saldo Lightning",
  "rachunek Lightning".
- The app's name (Platurum, like Electrum) is masculine as in the catalog ("Electrum nie był w stanie…"):
  "Platurum łączy się…", "w aplikacji Platurum".
- Quotation marks: „…” for UI names; straight quotes of the source may stay as in the catalog ('Dalej').
- Plural forms of this project (nplurals=3): form 0 = 1, form 1 = 2–4 (not 12–14), form 2 = 0, 5+, 12–14:
  1 blok / 2 bloki / 5 bloków. (Electrum's catalog uses 4 forms; this project's header has 3.)
- Time spans from `delta_time_str` stand inside "{} temu" ("{} ago") and "za {}" ("in {}"): "około" takes the
  genitive (około 1 minuty / 2 minut / 5 minut), seconds and "ponad" take the accusative (1 sekundę, ponad 2 lata).

## Terms

| English | Polish | note |
|---|---|---|
| wallet | portfel | catalog |
| wallet file | plik portfela | catalog |
| wallet balance | saldo portfela | |
| watching-only wallet | portfel tylko do obserwacji | catalog "tylko obserwowany"; tag "Watch only" = "Tylko obserwacja" |
| keystore | przechowalnia kluczy | catalog |
| cosigner | współsygnatariusz | catalog has "współpodpis" (= co-signature), meaning fixed |
| multisig wallet | portfel z wieloma podpisami | catalog |
| seed | ziarno | catalog ("z ziarna", "ziarno BIP39") |
| seed phrase | fraza ziarna | catalog has "szyfr ziarna"; "słowa ziarna" for the words |
| seed extension | rozszerzenie ziarna | catalog |
| passphrase | tekst szyfrujący | catalog; device "passphrases" = "hasła" (catalog, hardware plugins) |
| password | hasło | catalog |
| master public key | główny klucz publiczny | catalog |
| private key | klucz prywatny | catalog |
| derivation path | ścieżka derywacji | |
| script type | typ skryptu | |
| address | adres | catalog |
| receive addresses | adresy odbiorcze | the user's own receiving addresses |
| change / change address | reszta / adres reszty | catalog |
| coins | monety | catalog |
| UTXO | UTXO | |
| transaction | transakcja | catalog |
| transaction ID | ID transakcji | catalog |
| local transaction | transakcja lokalna | status "Lokalna" |
| child / parent transaction | transakcja pochodna / nadrzędna | catalog "transakcji pochodnych" |
| funding transaction | transakcja finansująca | |
| claim transaction | transakcja odbioru | swap |
| refund transaction | transakcja zwrotu | |
| closing transaction | transakcja zamykająca | |
| input / output | wejście / wyjście | catalog |
| confirmation | potwierdzenie (1 / 2 potwierdzenia / 5 potwierdzeń) | catalog |
| unconfirmed | niepotwierdzona (tx) / niepotwierdzone (amount) | |
| not verified | niezweryfikowana | SPV, not "unconfirmed" |
| frozen | zamrożony (address, coin) / zamrożone (funds) | |
| Freeze / Unfreeze | Zamroź / Odmroź | catalog "Zamroź" |
| unmatured | niedojrzałe | coinbase |
| balance | saldo | catalog |
| amount | kwota | catalog |
| fee | prowizja | catalog |
| mining fee | prowizja górnicza | catalog |
| fee rate / feerate / Rate | stawka prowizji | catalog; sat/vB, never an exchange rate |
| fixed rate | stały przelicznik | catalog (fee picker) |
| fee method: ETA / Mempool / Manual / FIXED | Szacowany czas dotarcia / Mempool / Ręcznie / STAŁA | catalog for ETA |
| target (fee) | cel | |
| relay fee | minimalna prowizja przekazania | |
| bump fee | Podbij prowizję | catalog |
| cancel transaction (RBF) | Anuluj transakcję | catalog |
| child pays for parent | Dziecko płaci za rodzica | catalog |
| broadcast | Transmituj / transmitowanie / przetransmitowano | catalog "Transmituj" |
| sign / signed / unsigned | Podpisz / podpisana / niepodpisana | catalog "Podpisz" |
| partially signed | częściowo podpisana | |
| sweep | Opróżnij / opróżnić (środki) | catalog "Opróżnij klucze prywatne" |
| invoice | rachunek | catalog "Rachunki" |
| offer (BOLT12) | oferta | BOLT12 offer (BR-631); «opłacić ofertę», «Płatność za ofertę»; not «rachunek» |
| Lightning invoice | rachunek Lightning | |
| payment request | żądanie płatności | catalog |
| paid / unpaid | Zapłacone / Niezapłacone | catalog "Zapłacone"; catalog "Niewydane" for Unpaid is wrong |
| expired / expiry | Wygasło / Wygasa | catalog |
| label | etykieta | catalog |
| description | opis | catalog |
| history | historia | catalog |
| contacts | kontakty | catalog |
| on-chain | on-chain | as in Polish wallet apps: "środki on-chain", "transakcja on-chain" |
| Lightning | Lightning | Latin letters |
| Lightning Network | sieć Lightning | |
| map of the Lightning Network / network graph / network map | mapa sieci Lightning / graf sieci / mapa sieci | |
| channel | kanał | catalog |
| channel backup | kopia zapasowa kanału | catalog |
| static channel backup | statyczna kopia zapasowa kanału | |
| recoverable channels | kanały możliwe do odzyskania | |
| open channel (button) | Otwórz kanał | |
| open channel (history label) | Otwarcie kanału | |
| close channel (button) | Zamknij kanał | |
| close channel (history label) | Zamknięcie kanału | |
| force-close | wymuszone zamknięcie / Wymuś zamknięcie | |
| delete channel | Usuń kanał | removes a closed channel from the list |
| capacity | pojemność | catalog |
| liquidity | płynność | |
| can send / can receive | Można wysłać / Można odebrać | catalog "Można wysłać" |
| local / remote balance | saldo lokalne / zdalne | |
| node | węzeł | catalog |
| node ID | ID węzła | catalog "Id kanału" pattern |
| remote node | zdalny węzeł | |
| peer | peer (peera, peery, peerów) | Polish crypto usage; "węzeł" is node |
| channel counterparty | druga strona kanału | |
| initiator | inicjator | |
| short channel ID | krótki identyfikator kanału | |
| trampoline | trampolina; routing trampolinowy; węzeł trampolinowy | |
| gossip | gossip | in prose: "routing lokalny (gossip)"; the label `Gossip` (Network page, home chip) = "Mapa sieci", its value line "mapa sieci %1%" |
| swap | swap (swapy, swapów) | |
| Swap (button) | Wymień | the button on the Channels tab that opens the swap (BR-478); the noun in sentences stays "swap" |
| submarine swap | swap submarine | "Płatności submarine" for "Submarine Payments" |
| swap provider | dostawca swapów | |
| Nostr relay | przekaźnik Nostr | |
| server | serwer | catalog |
| history server | serwer historii | |
| proxy | proxy | catalog |
| auto-connect | automatyczne łączenie | |
| connected / disconnected / connecting | połączono / rozłączony / łączenie | catalog "Rozłączony" |
| offline | offline | catalog |
| block / block height | blok / numer bloku | catalog |
| blockchain | łańcuch bloków | catalog |
| block header | nagłówek bloku | |
| fork / chain split | rozwidlenie / podział łańcucha | |
| hardware device | urządzenie sprzętowe | catalog |
| firmware | oprogramowanie układowe | catalog "Wersja oprogramowania" |
| settings / preferences | Ustawienia | catalog |
| enabled / disabled (status) | włączone / wyłączone | neuter, fits any subject |
| plugin | wtyczka | catalog |
| backup | kopia zapasowa | catalog |
| log | log / dziennik | "Zapisuj logi do pliku" |
| share (SLIP39) | udział | |
| dust | dust | catalog |
| two-factor authentication | uwierzytelnianie dwuskładnikowe | |
| chain tips | wierzchołki łańcucha | network page, fork warning |
| preimage | przeciwobraz | Lightning payment |
| payment hash | hash płatności | |
| routing hints | wskazówki routingu | invoice |
| fallback address | adres zapasowy | invoice |
| incoming / inbound liquidity | płynność przychodząca | |
| just-in-time channel | kanał otwierany przy odbiorze | |
| connect string | ciąg połączenia | |
| cooperative close / local force-close | zamknięcie kooperacyjne / lokalne wymuszone zamknięcie | |
| Authenticator (OTP app) | aplikacja uwierzytelniająca | "Google Authenticator" kept as name |
| BIP32 fingerprint | odcisk BIP32 | |
| derivation prefix | prefiks derywacji | |
| legacy / wrapped / native segwit (address type) | tradycyjny / opakowany SegWit / natywny SegWit | multisig = wielopodpisowy |
| tx input/output tags mine / accounting / reserve / billing | mój / księgowy / rezerwowy / rozliczeniowy | agree with "adres" |
| Share (button) | Udostępnij | |
| Scan (button) / Scan … (instruction) | Skanuj / Zeskanuj … | |
| Text size / As on the phone / %1 % (Settings › Appearance) | Rozmiar tekstu / Jak w telefonie / %1% | no space before %: "125%" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Motyw ikon / Bursztynowe pasmo / Pleciona linia / Wstążka / Pełna sylwetka / Codziennie nowy motyw | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Udostępnij pełny plik logu | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
