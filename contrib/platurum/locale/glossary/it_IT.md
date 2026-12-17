# Glossario italiano (it_IT)

Fonte dei termini: il catalogo italiano esistente di Electrum (`electrum.po`); dove manca o è sbagliato, il termine
usuale delle app wallet italiane (segnalato nella nota).

## Regole generali

- **Come ci si rivolge all'utente**: con il "tu" informale, come il catalogo esistente ("il tuo portafoglio",
  "Sei sicuro di voler…", "Se perdi il file del tuo portafoglio…"). Niente "Lei", niente "Si prega di" nei testi nuovi.
- **Pulsanti e voci di menu**: imperativo alla seconda persona singolare, come il catalogo ("Apri canale",
  "Chiudi", "Salva", "Incolla", "Congela", "Aumenta commissione", "Scansiona").
- **Titoli ed etichette**: sostantivo ("Impostazioni", "Dettagli del portafoglio", "Cronologia dell'indirizzo").
- **Domande di conferma**: "Vuoi …?" ("Vuoi chiudere Platurum?", "Vuoi aprire il canale Lightning?").
- **Stato dopo i due punti** ("Proxy: enabled"): aggettivo al maschile singolare minuscolo, forma neutra che regge
  dopo qualsiasi etichetta ("abilitato", "disabilitato", "non confermato"); dove un aggettivo non regge, un
  sostantivo ("aggiornamento in secondo piano %1").
- **Errori brevi**: "Impossibile + infinito" ("Impossibile connettersi: {}", "Impossibile salvare il registro").
- **In caricamento / in download**: "… è ancora in caricamento", "… è ancora in download ({}%)".
- **Restano in caratteri latini e non si traducono**: sat, sats, BTC, mBTC, msat, Electrum, Tor, LNURL, PSBT
  (maschile: "il PSBT", "PSBT ricevuto"), BOLT11, xpub, SegWit, CPFP, RBF, Nostr, HTLC, OpenAlias/Openalias,
  TrustedCoin, Google Authenticator, BIP39, SLIP39, SOCKS4/SOCKS5, Wi-Fi, il nome dell'app.
- **Lightning** resta "Lightning" (il catalogo non lo traduce mai): "rete Lightning", "saldo Lightning",
  "canale Lightning".
- **On-chain** resta "on-chain" (come il catalogo); "Onchain" della sorgente si scrive "On-chain".
- Punteggiatura: apostrofo dritto `'`; puntini "..." o "…" come nella sorgente.

## Termini

| English | Italiano | nota |
|---|---|---|
| wallet | portafoglio | catalogo (anche la vecchia forma "portafogli"; usare "portafoglio") |
| wallet file | file del portafoglio | catalogo |
| wallet details | Dettagli del portafoglio | catalogo |
| watching-only / watch-only wallet | portafoglio di sola osservazione; stato: "sola osservazione" | catalogo incoerente ("solo osservabile", "Guarda solo"); scelto "sola osservazione" |
| HD (wallet tag) | HD | |
| HW (hardware wallet tag) | HW | |
| hardware device | dispositivo hardware | catalogo |
| keystore | keystore | catalogo |
| cosigner / co-signer | cofirmatario | catalogo |
| multisig | multifirma | catalogo |
| seed | seed | catalogo ("Seed", "seed BIP39") |
| seed phrase | frase seed | |
| seed words | parole del seed | |
| passphrase | frase segreta | catalogo ("Passphrase:" → "Frase segreta:") |
| password | password | catalogo |
| private key | chiave privata | catalogo |
| public key / pubkey | chiave pubblica | catalogo |
| master public key | chiave pubblica principale | catalogo |
| channel | canale | catalogo |
| channel backup | backup del canale; plur. backup dei canali | catalogo |
| static channel backup | backup statico dei canali | catalogo |
| open channel | Apri canale | catalogo |
| close channel | Chiudi canale | catalogo |
| force-close (noun) | chiusura forzata | catalogo |
| force-close (verb) | forzare la chiusura | catalogo ("Se forzi la chiusura di questo canale") |
| request force-close | richiedere la chiusura forzata | catalogo |
| channel open (status) | canale aperto | |
| open a channel to you | aprire un canale verso di te | |
| node | nodo | catalogo |
| node id | ID nodo / ID del nodo | catalogo |
| node alias / node name | alias del nodo / nome del nodo | catalogo |
| peer | peer (invariabile) | catalogo; "%1 peers" → "%1 peer" (il catalogo "pari" è errato) |
| remote peer | peer remoto | catalogo |
| trampoline | trampolino | catalogo ("Trampolino", "modalità trampolino") |
| trampoline node | nodo trampolino | |
| trampoline routing | instradamento trampolino | catalogo usa anche "percorso del trampolino"; scelto "instradamento" |
| routing / route | instradamento / percorso | catalogo ("commissione massima di instradamento") |
| local routing | instradamento locale | |
| gossip | gossip | in prose: "instradamento locale (gossip)"; the label `Gossip` (Network page, home chip) = "Mappa della rete", its value line "mappa della rete %1%" |
| network graph | grafo della rete | catalogo ("grafo Lightning Network") |
| map of the Lightning Network / network map | mappa della rete Lightning / mappa della rete | |
| Lightning Network | rete Lightning | catalogo |
| swap | scambio | catalogo ("Swap" → "Scambio") |
| submarine swap | scambio submarine | catalogo ("Submarine scambio", "Submarine Swap") |
| swap provider | fornitore di scambio | catalogo |
| swap fee | commissione di scambio | catalogo |
| fee | commissione | catalogo |
| fee rate | tasso di commissione | catalogo |
| fixed (fee method) | FISSA | |
| bump fee | Aumenta commissione | catalogo |
| mempool | mempool (maschile: "nel mempool") | catalogo |
| invoice | fattura | catalogo |
| offer (BOLT12) | offerta | BOLT12 offer (BR-631); «offerta Lightning», «Pagamento di un'offerta»; not «fattura» |
| payment request | richiesta di pagamento | catalogo |
| request (noun) | richiesta | catalogo |
| preimage | preimmagine | catalogo nei testi; l'etichetta inglese "Preimage" del catalogo si traduce |
| address | indirizzo | catalogo |
| change (of a transaction) | resto | catalogo ("indirizzo di resto") |
| change address | indirizzo di resto | catalogo |
| transaction | transazione | catalogo |
| tx (abbreviation) | transazione / transazioni (con il numero) | il catalogo "Trasmissione" è errato |
| child transaction | transazione figlia | |
| funding transaction | transazione di finanziamento | catalogo |
| input / output | input / output | catalogo |
| confirmation | conferma | catalogo; abbreviato "conf." |
| confirmed / unconfirmed | confermato / non confermato | catalogo |
| block | blocco | catalogo |
| block header | intestazione del blocco | catalogo |
| block explorer | esploratore di blocchi | |
| fork detection | rilevamento dei fork | catalogo |
| mined | minata (transazione) | |
| lagging (server) | in ritardo | catalogo ("Il server è in ritardo") |
| history server | server di cronologia | catalogo |
| frozen | congelato | catalogo |
| Freeze / Unfreeze | Congela / Scongela | catalogo |
| balance | saldo | catalogo |
| amount | importo | catalogo |
| capacity | capacità | catalogo |
| receive capacity | capacità di ricezione | |
| liquidity | liquidità | |
| can send / can receive | Può inviare / Può ricevere | catalogo |
| send / receive / pay | Invia / Ricevi / Paga | catalogo |
| recipient | destinatario | catalogo |
| server | server (invariabile; anche "Servers" → "Server") | catalogo |
| proxy | proxy | catalogo |
| proxy server | server proxy | |
| label | etichetta | catalogo |
| <no label> | <nessuna etichetta> | il catalogo lascia l'inglese; tradotto |
| settings | Impostazioni | catalogo |
| preferences | Preferenze | catalogo |
| enabled / disabled (status) | abilitato / disabilitato | catalogo |
| turn on / turn off | attivare / disattivare | |
| broadcast | trasmettere (verbo) / trasmissione | catalogo |
| sign / signed | firmare / firmato | catalogo |
| sweep (private keys) | prelevare fondi da chiavi | il catalogo "Cancella" è errato (significa cancellare); "Sweep key(s)" → "Preleva fondi da chiave/i" |
| local (transaction) | locale | catalogo |
| crash report | segnalazione di crash | catalogo |
| log / log file | registro / file di registro | catalogo ("Vedi registro", "file di registro") |
| in the background | in secondo piano | |
| unmetered network | rete non a consumo | |
| clipboard | appunti | catalogo |
| scan | Scansiona | catalogo |
| QR code | codice QR | catalogo |
| connect / connecting | Connetti / Connessione… | |
| connected | connesso | catalogo |
| Done | Fatto | |
| Hide / Show | Nascondi / Mostra | catalogo |
| More options | Altre opzioni | |
| Allow | Consenti | |
| Discard | Scarta | |
| Theme / Light / Dark | Tema / Chiaro / Scuro | |
| Currency | Valuta | |
| legacy (p2pkh) | legacy (p2pkh) | termine tecnico del tipo di script, usuale nelle app italiane |
| OTP secret | segreto OTP | catalogo |
| 2FA | 2FA | catalogo |
| build (of the app) | versione | |
| Text size / As on the phone / %1 % (Settings › Appearance) | Dimensione del testo / Come sul telefono / %1% | no space before %: "125%" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Tema delle icone / Filo d'ambra / Linea intrecciata / Nastro / Silhouette piena / Un tema nuovo ogni giorno | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Condividi file di registro completo | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
| Lightning Node ID / Lightning Channels / Open Channel | ID nodo Lightning / Canali Lightning / Apri canale | BR-478: Italian word order and sentence case; a sentence that names the button quotes it the same: «Apri canale» |
| You can send / You can receive (Channels summary) | Può inviare / Può ricevere | BR-478: the same words as «Can send / Can receive» of Home and the explanation sheet |
