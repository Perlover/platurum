# French (fr_FR) glossary

Source of the terms: Electrum's existing French catalog (`electrum.po`, fr_FR); where it has none (or where it is
plainly wrong, e.g. "Open channel" = "Canal ouvert", "Channel Backup" = "Sauvegarde de la chaîne"), the usual term of
French wallet apps.

## Conventions

- **Address**: formal "vous" / "votre" / "vos" (as the catalog does everywhere). Requests start with "Veuillez …"
  where the English has "Please".
- **Buttons and menu items**: infinitive ("Enregistrer", "Annuler", "Fermer le canal", "Signer", "Diffuser",
  "Balayer", "Ouvrir un canal", "Augmenter les frais…"). Confirmation button "Ok" (as the catalog).
- **Titles and labels**: noun phrase with only the first word capitalised ("Détails du portefeuille",
  "Taux de frais"), no final period.
- **Setting titles** (switches): infinitive phrase ("Mettre à jour le graphe du réseau en arrière-plan").
- **Progress texts**: noun + "…" / "en cours" ("Connexion…", "Ouverture du canal...", "Fermeture...").
  The ellipsis is copied as in the source ("..." or "…").
- **Status after a colon** ("Proxy: enabled"): lower-case participle/adjective in the masculine singular, which
  French uses as the neutral form: "activé", "désactivé", "connecté", "bloqué". No article.
- **Punctuation**: as the catalog, a normal space before ":", "?", "!" ("Montant :", "Êtes-vous sûr ?",
  "Succès !"). A source ending in ": " keeps the trailing space ("… : ").
- **Quotation marks** for UI names: « … » (with spaces inside); the English 'Send' becomes « Envoyer ».
- **Never translated** (Latin letters as is): sat, sats, BTC, mBTC, msat, Lightning, Bitcoin, Electrum, Platurum,
  Tor, LNURL, PSBT, BOLT11, BIP39, SLIP39, xpub, xprv, SegWit, CPFP, RBF, Nostr, HTLC, SCID, UTXO, TrustedCoin,
  Mempool, Proxy, OTP, 2FA, HD, HW.
- **Lightning**: stays "Lightning" in sentences and compounds ("facture Lightning", "canal Lightning",
  "Activer Lightning"); the catalog writes the bare label "Lightning" (balance, network page, preferences) as
  "Réseau Lightning". "Lightning Network" = "réseau Lightning".
- **Time spans** from `delta_time_str` ("about {} days", "over {} years") are inserted into "{} ago" = "il y a {}"
  and "in {}" = "dans {}": "environ {} jours", "plus de {} ans".
- **Plural forms**: French has 2 forms; form 0 is used for n = 0 and n = 1, form 1 for n ≥ 2. The count
  placeholder is kept in both forms.

## Terms

| English | French | note |
|---|---|---|
| wallet | portefeuille | catalog |
| wallet details | Détails du portefeuille | page title |
| watching-only / watch-only wallet | portefeuille spectateur | catalog; tag "Watch only" = "Spectateur" |
| keystore | magasin de clés | catalog |
| cosigner / co-signer | cosignataire | catalog |
| multisig / multi-sig wallet | portefeuille multi-signatures | catalog |
| seed | graine | catalog |
| seed phrase | phrase de graine | |
| seed extension / custom words | extension de graine / mots personnalisés | catalog |
| passphrase | phrase secrète | |
| password | mot de passe | catalog |
| master public key | clé publique maîtresse | catalog |
| master key / master private key | clé maîtresse / clé privée maîtresse | catalog |
| private key | clé privée | catalog |
| derivation path | chemin de dérivation | catalog |
| script type | type de script | catalog |
| hardware wallet (HW) | portefeuille matériel (HW) | tag stays "HW" |
| 2FA / two-factor authentication | 2FA / authentification à deux facteurs | catalog |
| OTP secret | secret OTP | |
| biometric authentication | authentification biométrique | |
| address | adresse | catalog |
| receive / change / imported addresses | adresses de réception / de monnaie / importées | catalog "adresse de monnaie" |
| coin (UTXO) | pièce | catalog "Pièces" |
| funds | fonds | catalog |
| transaction | transaction | short "tx" after a count = "transaction / transactions" |
| transaction history | historique des transactions | |
| child / parent transaction | transaction enfant / parente | catalog "Parent non confirmé" |
| funding transaction | transaction de financement | |
| claim / claiming transaction | transaction de réclamation | |
| refund transaction | transaction de remboursement | |
| commitment transaction | transaction d'engagement | |
| closing transaction | transaction de fermeture | |
| local (transaction) | local | catalog status "Local" |
| confirmation | confirmation | short "conf." = "conf." |
| confirmed / unconfirmed | confirmé / non confirmé | catalog |
| balance | solde | catalog |
| amount | montant | catalog |
| fee | frais (m. pl.) | catalog |
| mining fee | frais de minage | catalog |
| fee rate / feerate | taux de frais | catalog sentences |
| bump fee | augmenter les frais | catalog "Impossible d'augmenter les frais"; button "Augmenter les frais..." |
| fee estimates | estimations de frais | |
| invoice | facture | catalog |
| offer (BOLT12) | offre | BOLT12 offer (BR-631); «offre Lightning», «Paiement d'une offre»; not «facture» |
| payment request | demande de paiement | catalog |
| request (receive) | demande | catalog |
| label (user note) | libellé | catalog; "<no label>" = "<aucun libellé>" |
| label (pseudonym in shared logs) | étiquette | not the user's label |
| send / receive / pay | envoyer / recevoir / payer | buttons: Envoyer / Recevoir / Payer |
| recipient / payee | destinataire / bénéficiaire | catalog |
| can send / can receive | Peut envoyer / Peut recevoir | catalog |
| You can send / You can receive | Vous pouvez envoyer / Vous pouvez recevoir | |
| capacity | capacité | catalog |
| receiving / sending capacity | capacité de réception / d'envoi | |
| liquidity / incoming (inbound) liquidity | liquidité / liquidité entrante | |
| frozen | bloqué | catalog |
| Freeze / Unfreeze | Bloquer / Débloquer | buttons, catalog |
| enabled / disabled | activé / désactivé | status, lower case |
| Enable / Disable | Activer / Désactiver | buttons |
| broadcast | diffuser / diffusion | catalog; button "Diffuser" |
| sign | signer | button "Signer" |
| sweep | balayer | catalog; button "Balayer..." |
| on-chain | sur la chaîne | catalog; label "On-chain" = "Sur la chaîne"; "On-chain only" = "Sur la chaîne uniquement" |
| Lightning Network | réseau Lightning | |
| network map / map of the Lightning Network | carte du réseau / carte du réseau Lightning | |
| network graph | graphe du réseau | |
| channel | canal (pl. canaux) | catalog |
| open a channel | ouvrir un canal | button "Ouvrir un canal" (catalog's "Canal ouvert" is wrong) |
| close a channel | fermer le canal | catalog |
| cooperative close | fermeture coopérative | catalog |
| force-close (noun) | fermeture forcée | catalog |
| force-close a channel | forcer la fermeture du canal | |
| request force-close | demander une fermeture forcée | |
| channel backup | sauvegarde de canal | catalog "sauvegardes de canaux" |
| static channel backups | sauvegardes de canaux statiques | catalog |
| recoverable channels | canaux récupérables | catalog |
| just-in-time channel | canal à la demande | |
| initiator | initiateur | |
| node | nœud | catalog |
| node id | ID de nœud | catalog |
| node name / alias | nom du nœud | |
| peer / remote peer | pair / pair distant | catalog |
| channel peers | pairs des canaux | |
| counterparty | contrepartie | |
| trampoline | trampoline | catalog keeps it |
| trampoline routing | routage trampoline | |
| trampoline node | nœud trampoline | |
| local routing (gossip) | routage local (gossip) | |
| gossip | gossip | protocol name in prose; the label `Gossip` (Network page, home chip) = "Carte du réseau", its value line "carte du réseau %1%" |
| route | route | catalog "acheminer" for "route" (verb) |
| routing hints | indications de routage | |
| swap | échange | catalog |
| submarine swap | échange sous-marin | |
| Submarine Payments | Paiements sous-marins | |
| swap provider / swap server | fournisseur d'échange / serveur d'échange | |
| preimage | préimage | |
| server / history server | serveur / serveur d'historique | catalog |
| server is lagging | le serveur est en retard | |
| fork detection | détection des forks | |
| block header | en-tête de bloc | |
| block | bloc | |
| Nostr relay | relais Nostr | |
| proxy | proxy | catalog |
| settings / preferences | Paramètres / Préférences | catalog |
| theme: System / Light / Dark | Thème : Système / Clair / Sombre | |
| fiat currency | monnaie fiduciaire | catalog |
| exchange rate | taux de change | catalog |
| capital gains | plus-values | |
| More (settings section) | Plus | |
| More options (overflow menu) | Plus d'options | |
| plugin | plugin | catalog |
| log / log file | journal / fichier journal | |
| crash report | rapport de plantage | |
| scan / scan QR code | Scanner / Scanner un code QR | |
| paste | Coller | |
| connect / connecting… | Se connecter / Connexion… | |
| copied! | Copié ! | catalog |
| done | Terminé | |
| hide / show | Masquer / Afficher | |
| open / discard | Ouvrir / Ignorer | |
| allow | Autoriser | |
| keep | Conserver | |
| recent (home list title) | Récent | |
| Fatal (header before a message) | Erreur fatale | pairs with "Warning" = "Attention" (catalog) |
| about ... | À propos de ... | catalog "À propos d'Electrum" |
| word (seed keyboard key) | mot | |
| share (SLIP39) | part | |
| billing | facturation | |
| password strength: Weak / Medium / Strong / Very Strong | Faible / Moyen / Fort / Très fort | agrees with "mot de passe" |
| Text size / As on the phone / %1 % (Settings › Appearance) | Taille du texte / Comme sur le téléphone / %1 % | no-break space (U+00A0) before %: "125 %" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Thème d'icônes / Brin d'ambre / Ligne tressée / Ruban / Silhouette pleine / Un nouveau thème chaque jour | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Partager le fichier journal complet | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
