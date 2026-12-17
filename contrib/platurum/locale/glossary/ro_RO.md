# Glosar românesc (ro_RO)

Sursa termenilor: catalogul românesc existent al Electrum (`electrum.po`, mic, ~460 de șiruri, cu greșeli); unde
lipsește sau este greșit, termenul obișnuit al aplicațiilor-portofel românești (semnalat în notă).

## Reguli generale

- **Adresarea către utilizator**: cu „tu” informal, cum face majoritatea catalogului („Ești sigur că vrei…”,
  „Istoricul portofelului tău”, „Te rugăm să introduci parola”, „Dacă îți pierzi…”). Catalogul amestecă uneori
  „dumneavoastră” / „Vă rugăm”; în textele noi NU se folosește forma de politețe.
- **Butoane și meniuri**: imperativ, persoana a II-a singular, ca în catalog („Trimite”, „Primește”, „Salvează”,
  „Anulează”, „Închide”, „Copiază”, „Importă”, „Semnează”, „Îngheață”).
- **Titluri și etichete**: substantiv („Setări”, „Detaliile adresei”, „Istoricul adresei”).
- **Întrebări de confirmare**: „Vrei să …?” („Vrei să închizi canalul Lightning?”, „Vrei să semnezi mesajul?”).
- **Stare după două puncte** („Proxy: enabled”): adjectiv la masculin/neutru singular, cu literă mică, formă care
  stă după orice etichetă („activat”, „dezactivat”, „neconfirmat”, „înghețat”).
- **Erori scurte**: „Nu s-a putut + participiu” („Nu s-a putut conecta: {}”, „Nu s-a putut salva jurnalul”).
- **Plural** (3 forme): 1 → „1 bloc”; 0, 2–19 (și 101–119…) → „{} blocuri”; 20+ → „{} de blocuri” (cu „de”).
- **Rămân cu litere latine, netraduse**: sat, sats, BTC, mBTC, msat, Electrum, Tor, LNURL, PSBT, BOLT11, xpub,
  SegWit, CPFP, RBF, Nostr, HTLC, OpenAlias, TrustedCoin, Google Authenticator, BIP39, SLIP39, Wi-Fi, numele
  aplicației.
- **Lightning** rămâne „Lightning” (catalogul nu îl traduce): „rețeaua Lightning”, „canal Lightning”,
  „soldul Lightning”.
- **On-chain** rămâne „on-chain” (sursa „onchain” se scrie „on-chain”).
- Diacritice cu virgulă dedesubt: ș, ț (nu ş, ţ). Ghilimele românești „…” în textele noi; apostroful sursei
  ('Send') se păstrează ca ghilimele „Trimite”.

## Termeni

| English | Română | notă |
|---|---|---|
| wallet | portofel | catalog |
| wallet file | fișierul portofelului | catalog |
| watching-only wallet | portofel doar pentru vizualizare; stare: „doar vizualizare” | catalogul: „doar de văzut”, „poate fi doar văzut”; ales mai clar |
| hardware device | dispozitiv hardware | |
| keystore | depozit de chei | |
| cosigner | cosemnatar | catalog |
| multisig | multisemnătură | catalog („multi-semnătură”) |
| seed | fraza secretă (cuvintele secrete) | catalog („Seed” → „Secret”, „seed phrase” → „fraza secretă”) |
| seed words | cuvintele secrete | catalog |
| seed extension | extensia frazei secrete | catalog („Extensia secretului”) |
| passphrase | frază de acces | catalog („Passphrase:” → „Frază de acces:”); NU „frază secretă” (aceea e seed-ul) |
| password | parolă | catalog |
| PIN | PIN | |
| private key / public key | cheie privată / cheie publică | catalog |
| master public key | cheie publică principală | catalog |
| master key | cheie principală | |
| derivation path | cale de derivare | |
| script type | tip de script | |
| channel | canal (pl. canale) | |
| channel backup | copie de rezervă a canalului; pl. copii de rezervă ale canalelor | catalog („copie de rezervă”) |
| static channel backup | copie de rezervă statică | |
| open channel | Deschide canal (buton) / Deschidere canal (etichetă istoric) | |
| close channel | Închide canal (buton) / Închidere canal (etichetă istoric) | |
| force-close (noun / verb) | închidere forțată / a închide forțat | |
| request force-close | a cere închiderea forțată | |
| node | nod (pl. noduri) | |
| node id | ID-ul nodului | |
| peer | partener (nod partener; pl. parteneri) | |
| remote node / remote peer | nodul la distanță / partenerul la distanță | |
| trampoline | trampolină | |
| trampoline routing | rutare prin trampolină | |
| local routing | rutare locală | |
| route / path | rută | |
| gossip | gossip | |
| network graph / map of the Lightning Network | graful rețelei / harta rețelei Lightning | |
| swap | schimb | |
| submarine swap | schimb submarin | |
| Submarine Payments | Plăți submarine | |
| swap provider | furnizor de schimb | |
| swap fee | comision de schimb | |
| fee | comision | catalog |
| mining fee | comision de minare | catalog |
| fee rate / feerate | rata comisionului (sat/vB) | NU curs valutar |
| fixed (fee method) | FIX | |
| ETA / Mempool (fee methods) | ETA / Mempool | |
| bump fee | Crește comisionul | catalog („Increase fee”); „Comision de trimitere” din catalog e greșit |
| relay fee | comision minim de retransmitere | |
| mempool | mempool | |
| invoice | factură | catalog |
| offer (BOLT12) | ofertă | BOLT12 offer (BR-631); «ofertă Lightning», «Plata unei oferte»; not «factură» |
| payment request / request | cerere de plată / cerere | catalog |
| preimage | preimagine | |
| address | adresă | catalog |
| change (of a transaction) | rest | catalogul „schimbătoare” e greșit |
| change address | adresă de rest | |
| receive addresses | adrese de primire | adresele proprii |
| transaction / tx | tranzacție | catalog |
| funding transaction | tranzacție de finanțare | |
| claim transaction | tranzacție de revendicare | |
| refund transaction | tranzacție de rambursare | |
| child / parent transaction | tranzacție copil / tranzacție părinte | catalog („Copilul plătește pentru părinte”) |
| input / output | intrare / ieșire | catalog |
| confirmation | confirmare; abreviat „conf.” | catalog |
| confirmed / unconfirmed | confirmat / neconfirmat | |
| not verified | neverificat | (SPV) |
| local (transaction) | locală | |
| block | bloc (pl. blocuri) | |
| block header | antet de bloc | |
| frozen | înghețat | catalog („ai înghețat”) |
| Freeze / Unfreeze | Îngheață / Dezgheață | |
| balance | sold | și etichetele (BR-478: „Balanţă” al catalogului Electrum înlocuit cu „Sold”) |
| (letters) | ș ț (comma below) | BR-478: never ş ţ with a cedilla (Electrum's «Balanţă», «Reţea»); the Balance labels say «Sold» |
| amount | sumă | catalog |
| capacity | capacitate | |
| liquidity | lichiditate | |
| can send / can receive | Poate trimite / Poate primi | |
| send / receive / pay | Trimite / Primește / Plătește | catalog |
| paid / unpaid | plătit / neplătită (factură) | catalog („Plătit”) |
| expiry / expired | expirare / expirat | catalog („Expirat”) |
| recipient / payee | destinatar | catalog |
| server | server (pl. servere) | catalog |
| history server | server de istoric | |
| proxy | proxy | catalog |
| label | etichetă | catalog |
| settings / preferences | Setări | catalog |
| enabled / disabled | activat / dezactivat | catalog |
| turn on / turn off | a activa / a dezactiva | |
| broadcast | a transmite (în rețea) / transmitere | catalogul folosește „Trimite”, care se confundă cu Send |
| sign / signed / unsigned | a semna / semnat / nesemnat | catalog |
| sweep | a colecta (fondurile); colectare | catalogul „Trage” (butoanele vechi rămân) |
| lagging (server) | rămas în urmă | |
| fork | ramificare (fork) | |
| log | jurnal | |
| crash report | raport de eroare | |
| clipboard | clipboard | catalog |
| QR code | cod QR | catalog |
| scan | Scanează | |
| connect / connecting / connected | Conectează / Se conectează / Conectat | catalog („Deconectat”) |
| offline / online | offline / online | catalog („Deconectat” pentru Offline la stare) |
| More options | Mai multe opțiuni | |
| Edit | Editează | |
| Default | Implicit | |
| Done | Gata | |
| Show / Hide | Arată / Ascunde | catalog |
| theme | temă | |
| firmware | firmware | |
| plugin | plugin | catalog („Plugin-uri”) |
| two-factor authentication (2FA) | autentificare cu doi factori (2FA) | |
| share (SLIP39) | fragment | |
| mnemonic | mnemonic | |
| sighash | sighash | |
| dust | praf (dust) | |
| unmatured (balance) | nematurizat | monede coinbase încă nematurizate |
| just-in-time channel | canal (deschis) la cerere | |
| Nostr relays | relee Nostr | catalogul aplicației |
| Max Forward / Max Reverse (swap) | Maxim direct / Maxim invers | direct = on-chain → Lightning |
| payment hash / preimage | hash-ul plății / preimagine | |
| routing hints | indicii de rutare | |
| fallback address | adresă de rezervă | |
| funding outpoint | ieșirea de finanțare (outpoint) | |
| chain tips | vârfurile lanțului | |
| biometric authentication | autentificare biometrică | |
| Paste / Share / Copied! | Lipește / Partajează / Copiat! | |
| mine (tx input/output tag) | proprie | adresa proprie |
| legacy / wrapped / native segwit | clasic / segwit încapsulat / segwit nativ | |
| password strength Weak/Medium/Strong | Slabă / Medie / Puternică | |
| Text size / As on the phone / %1 % (Settings › Appearance) | Dimensiunea textului / Ca pe telefon / %1 % | no-break space (U+00A0) before %: "125 %" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Tema pictogramelor / Șuviță de chihlimbar / Linie împletită / Panglică / Siluetă plină / O temă nouă în fiecare zi | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Partajează fișierul jurnal complet | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
| You can send / You can receive (Channels summary) | Poate trimite / Poate primi | BR-478: the same words as «Can send / Can receive» of Home and the explanation sheet |
