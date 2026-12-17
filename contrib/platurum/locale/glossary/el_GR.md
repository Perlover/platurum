# Greek (el_GR) glossary

Source of the terms: Electrum's existing Greek catalog (`electrum.po`, el_GR); where it has none, the usual term of
Greek wallet apps.

## Conventions

- **Address**: polite plural "εσείς" ("Θέλετε να…", "Εισαγάγετε…", "το πορτοφόλι σας"), as the catalog does.
  Never the singular "εσύ". "Please" is usually left out (a polite imperative is enough); the catalog's
  "Παρακαλώ …" may stay in older strings.
- **Buttons, menu items, setting titles**: verbal noun, as the catalog does ("Αποστολή", "Αποθήκευση", "Κλείσιμο
  καναλιού", "Άνοιγμα καναλιού", "Αύξηση χρέωσης", "Πάγωμα", "Ενεργοποίηση…"). Setting titles without a final period.
  Exceptions kept from the catalog: "Receive" = "Λάβετε", "Sweep" = "Σαρώστε".
- **Progress texts**: verbal noun + "..." ("Σύνδεση...", "Υπογραφή συναλλαγής...", "Άνοιγμα καναλιού...").
- **Questions** end with the Greek question mark ";" (not "?"). A source ";" inside a sentence becomes "·".
- **Status after a colon** ("Proxy: enabled"): lower-case neuter participle/adjective, no article:
  "ενεργοποιημένο", "απενεργοποιημένο", "συνδεδεμένο". A standalone status that may stand for any subject uses a
  neutral phrase where possible: "Χωρίς επιβεβαίωση" (Unconfirmed), "Χωρίς επαλήθευση" (Not verified).
  Transaction statuses are feminine (η συναλλαγή): "Τοπική", "Υπογεγραμμένη", "Ανυπόγραφη".
- **Never translated** (Latin letters as is): sat, sats, BTC, mBTC, msat, satoshi, Lightning, Bitcoin, Electrum,
  the app's name, Tor, LNURL, PSBT, BOLT11, xpub, SegWit, CPFP, RBF, Nostr, HTLC, UTXO, TrustedCoin, OpenAlias,
  Mempool (fee method and "mempool" in sentences), gossip, trampoline, Wi-Fi, PIN, QR, 2FA. Device and product names
  (Ledger, Trezor, BitBox02, Digital Bitbox, Jade, Google Authenticator) stay as they are, with the neuter article
  ("το Ledger σας").
- **Lightning**: the catalog has no translation of it; it stays "Lightning" ("κανάλι Lightning", "δίκτυο Lightning",
  "παραστατικό Lightning").
- **bitcoin** as the coin in sentences: "bitcoin" (invariable, Latin), as the catalog writes "Bitcoin".
- Quotation marks for UI names and quoted words: «…».
- Time spans of `delta_time_str` are used only after "πριν από {}" (the future has its own keys since BR-213), so
  they take the accusative ("περίπου 1 μήνα"); more than N years = "{} και πλέον χρόνια" (BR-444: «πριν από πάνω
  από N χρόνια» read clumsy).
- **Block** = "μπλοκ" (invariable: 1 μπλοκ, 6 μπλοκ).
- **Change**: the catalog's fixed phrase "διευθύνσεις εναλλαγής" (change addresses) is kept; the change MONEY of a
  transaction is "ρέστα" ("εκροή ρέστων", "Αποστολή ρέστων στο Lightning"), never "αλλαγή".

## Terms

| English | Greek | note |
|---|---|---|
| wallet | πορτοφόλι | catalog |
| wallet details | Λεπτομέρειες πορτοφολιού | catalog |
| watching-only / watch-only wallet | πορτοφόλι μόνο παρακολούθησης | tag "Watch only" = "Μόνο παρακολούθηση" (catalog) |
| keystore | χώρος αποθήκευσης κλειδιών | catalog |
| cosigner | συνυπογράφων | |
| multisig wallet | πορτοφόλι πολλαπλών υπογραφών | |
| seed / seed words / recovery words | λέξεις ανάκτησης | BR-415 (04.12.2026): Electrum's «λέξεις κλειδιά» / «Λέξη κλειδί» reads as «keywords» and clashes with κλειδί = key (a second reader confirmed it); feminine plural, gen. των λέξεων ανάκτησης, with σας «ανάκτησής σας»; label "Seed" = «Λέξεις ανάκτησης»; Electrum's keys carry an overrides.tsv row with reason term-review; never «λέξεις κλειδιά» or «σπόρος» again |
| seed word (one) | λέξη ανάκτησης | |
| passphrase | συνθηματική φράση | |
| password | κωδικός πρόσβασης | catalog |
| master key | κύριο κλειδί | |
| private key / public key | ιδιωτικό κλειδί / δημόσιο κλειδί | catalog |
| derivation path | διαδρομή παραγωγής | |
| script type | τύπος σεναρίου | |
| hardware device | συσκευή υλικού | |
| firmware | υλικολογισμικό | |
| pair / pairing | συζεύξετε / σύζευξη | |
| address | διεύθυνση | catalog |
| receive addresses | διευθύνσεις λήψης | the user's own receiving addresses |
| change addresses | διευθύνσεις εναλλαγής | catalog |
| change (money of a tx) | ρέστα | "εκροή ρέστων" |
| address history | Ιστορικό διεύθυνσης | |
| transaction | συναλλαγή | catalog; short "tx" in a row = συναλλαγή / συναλλαγές |
| transaction history | ιστορικό συναλλαγών | |
| parent / child transaction | γονική / θυγατρική συναλλαγή | |
| funding transaction | συναλλαγή χρηματοδότησης | |
| claim transaction | συναλλαγή διεκδίκησης | |
| refund transaction | συναλλαγή επιστροφής χρημάτων | |
| commitment transaction | συναλλαγή δέσμευσης | |
| input / output (of a tx) | εισροή / εκροή | catalog ("Εισροές" / "Εκροές") |
| dust | σκόνη | "όριο σκόνης", "εκροές σκόνης" |
| confirmation | επιβεβαίωση | catalog; short "conf." = "επιβ." |
| confirmed | επιβεβαιωμένο | |
| unconfirmed | Χωρίς επιβεβαίωση (status) / ανεπιβεβαίωτη (in a sentence) | |
| not verified (SPV) | Χωρίς επαλήθευση | not "unconfirmed" |
| local (transaction) | Τοπική | |
| signed / unsigned / partially signed | Υπογεγραμμένη / Ανυπόγραφη / Μερικώς υπογεγραμμένη | tx statuses |
| balance | υπόλοιπο | catalog |
| funds | κεφάλαια | catalog |
| amount | ποσό | catalog |
| total | Σύνολο | |
| frozen | παγωμένο (balance) / παγωμένη (address) | deliberately frozen by the user |
| freeze / unfreeze | Πάγωμα / Ξεπάγωμα | buttons; verb "παγώνετε" (catalog "παγώσει") |
| unmatured | Μη ώριμο | |
| on-chain | εντός αλυσίδας | label "On-chain" = "Εντός αλυσίδας" |
| blockchain | αλυσίδα μπλοκ | catalog "Αλυσίδα των Μπλόκ" |
| block / block header | μπλοκ / κεφαλίδα μπλοκ | |
| fork / chain split | διακλάδωση / διάσπαση της αλυσίδας | |
| fee | χρέωση | catalog |
| mining fee | χρέωση εξόρυξης | |
| relay fee | χρέωση αναμετάδοσης | |
| fee rate / feerate | συντελεστής χρέωσης | sat/vB; never an exchange rate |
| fee estimates | εκτιμήσεις χρέωσης | |
| bump fee | Αύξηση χρέωσης | |
| Target (fee) | Στόχος | |
| ETA (fee method) | Εκτίμηση χρόνου | the three methods: Εκτίμηση χρόνου, Mempool, Χειροκίνητα |
| Manual (fee method) | Χειροκίνητα | set by hand |
| cancel transaction (RBF) | Ακύρωση συναλλαγής | catalog |
| exchange rate / historic rates | συναλλαγματική ισοτιμία / ιστορικές ισοτιμίες | fiat exchange rates |
| fiat | τοπικό νόμισμα | |
| invoice | παραστατικό | catalog ("Invoices" = "Παραστατικά") |
| offer (BOLT12) | προσφορά | BOLT12 offer (BR-631); «προσφορά Lightning», «Πληρωμή προσφοράς»; not «παραστατικό» |
| Lightning invoice | παραστατικό Lightning | |
| payment request / request | αίτηση πληρωμής / αίτηση | catalog |
| paid / unpaid | Πληρωμένα (catalog) / Απλήρωτο | invoice statuses |
| expired / expiry | Έληξε / Λήξη | catalog |
| broadcast | Μετάδοση (button) / μεταδόθηκε | catalog |
| sign / signature | Υπογραφή | catalog |
| sweep | Σαρώστε (button, catalog) / σάρωση | "Συναλλαγή σάρωσης" |
| label | ετικέτα | catalog |
| contacts | επαφές | catalog |
| coins | νομίσματα | catalog |
| node | κόμβος | |
| node id | αναγνωριστικό κόμβου | |
| node name | Όνομα κόμβου | |
| peer | ομότιμος κόμβος | |
| remote node / remote peer | απομακρυσμένος κόμβος / απομακρυσμένος ομότιμος κόμβος | |
| channel | κανάλι | catalog |
| channel id | αναγνωριστικό καναλιού | catalog |
| open channel | Άνοιγμα καναλιού | catalog |
| close channel | Κλείσιμο καναλιού | catalog |
| delete channel | Διαγραφή καναλιού | catalog |
| force-close | αναγκαστικό κλείσιμο / κλείσετε αναγκαστικά | |
| channel backup | αντίγραφο ασφαλείας καναλιού | catalog "αντίγραφο ασφαλείας" |
| static backup | στατικό αντίγραφο ασφαλείας | |
| recoverable channels | ανακτήσιμα κανάλια | |
| capacity | χωρητικότητα | catalog |
| liquidity | ρευστότητα | |
| can send / can receive | Μπορείτε να στείλετε / Μπορείτε να λάβετε | catalog ("You can send") |
| route / routing | διαδρομή / δρομολόγηση | |
| trampoline routing | δρομολόγηση trampoline | |
| gossip / local routing | gossip / τοπική δρομολόγηση | |
| network graph / map of the Lightning Network | γράφος δικτύου / χάρτης του δικτύου Lightning | |
| forwarding | Προώθηση | |
| swap | ανταλλαγή | |
| submarine swap | υποβρύχια ανταλλαγή | |
| Submarine Payments | Υποβρύχιες πληρωμές | |
| swap provider / swap server | πάροχος ανταλλαγών / διακομιστής ανταλλαγών | |
| Nostr relay | αναμεταδότης Nostr | |
| server | διακομιστής | catalog |
| history server | διακομιστής ιστορικού | |
| proxy | μεσολαβητής | catalog |
| auto-connect | Αυτόματη σύνδεση | catalog |
| connected / disconnected | Συνδεδεμένο / Αποσυνδεδεμένο | status |
| connecting | Σύνδεση | catalog |
| offline / online | εκτός σύνδεσης / συνδεδεμένοι | |
| settings / preferences | Ρυθμίσεις / Προτιμήσεις | catalog |
| enabled / disabled | ενεργοποιημένο / απενεργοποιημένο | status |
| enable / disable | Ενεργοποίηση / Απενεργοποίηση | catalog |
| plugin | προσθήκη | catalog |
| log / log file | αρχείο καταγραφής | catalog "καταγραφή" |
| two-factor authentication | έλεγχος ταυτότητας δύο παραγόντων | |
| share (SLIP39) | μερίδιο | |
| mnemonic | μνημονική φράση | |
| OK | Αποδοχή / ΟΚ | catalog |
| Cancel | Ακύρωση | catalog |
| More options | Περισσότερες επιλογές | |
| Weak / Medium / Strong / Very Strong | Αδύναμος / Μέτριος / Ισχυρός / Πολύ ισχυρός | password strength |
| locktime | χρόνος κλειδώματος | |
| mainnet | κύριο δίκτυο | |
| Share (button) | Κοινοποίηση | |
| payment hash | κατακερματισμός πληρωμής | |
| preimage | προεικόνα | |
| Technical properties | Τεχνικά χαρακτηριστικά | |
| short channel ID / SCID alias | σύντομο αναγνωριστικό καναλιού / ψευδώνυμο SCID | |
| cooperative close | συνεργατικό κλείσιμο | |
| just-in-time channel | κανάλι κατά τη λήψη | opened while receiving |
| forward / reverse swap | ευθεία / αντίστροφη ανταλλαγή | |
| master public key | κύριο δημόσιο κλειδί | |
| seed extension / custom words | επέκταση των λέξεων ανάκτησης / προσαρμοσμένες λέξεις | |
| biometric authentication | βιομετρικός έλεγχος ταυτότητας | |
| scan (button) / Scan … (instruction) | Σάρωση / Σαρώστε … | |
| present (QR to a device) | Δείξτε | |
| signing device | συσκευή υπογραφής | |
| tags mine / reserve / billing | δική σας / αποθεματική / τιμολόγηση | tx input/output tags |
| Text size / As on the phone / %1 % (Settings › Appearance) | Μέγεθος κειμένου / Όπως στο τηλέφωνο / %1% | no space before %: "125%" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Θέμα εικονιδίων / Κεχριμπαρένιο νήμα / Πλεκτή γραμμή / Κορδέλα / Συμπαγής σιλουέτα / Νέο θέμα κάθε μέρα | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Κοινοποίηση πλήρους αρχείου καταγραφής | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
