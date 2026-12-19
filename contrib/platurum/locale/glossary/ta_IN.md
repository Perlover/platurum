# Glossary: Tamil, ta_IN

Rules of this language (follow STYLE.md first):

- **Existing catalog**: Electrum's ta_IN catalog is tiny (≈20 distinct strings). What it fixes is kept: தொகை
  (Amount), முகவரி (Address), இருப்பு தொகை (Balance), பரிவர்த்தனை (transaction), கட்டணம் (fee), விவரங்கள்,
  விளக்கம், தேதி, தொடர்புகள், நீக்கு (Delete), அழி (Clear), ரத்து (Cancel), மூடல் (Close, generic), நகலெடு (copy).
  Everything else below is the usual vocabulary of Tamil phone and payment apps.
- **Addressing the user**: polite "நீங்கள்" / "உங்கள்" (உங்கள் வாலட்), as the catalog does ("நீங்கள் அதை
  மாற்றிக்கொள்ளலாம்"). Requests use the polite "-வும்" form: உள்ளிடவும், சரிபார்க்கவும், காத்திருக்கவும்;
  "Please" = தயவுசெய்து only where the source has it.
- **Buttons and menu items**: the bare imperative, as the catalog does (நீக்கு, அழி): அனுப்பு, பெறு, நகலெடு, ஒட்டு,
  சேமி, திற, மூடு, உறையவை, உறைநிலை நீக்கு, கையொப்பமிடு, ஒளிபரப்பு, ஏற்றுமதி செய், இறக்குமதி செய்.
  Cancel = ரத்து (catalog). Titles and labels are nouns: சேனல் விவரங்கள், பரிவர்த்தனை வரலாறு.
  A transaction label written by code ("Open channel", "Close channel" in history) is a noun: சேனல் திறப்பு,
  சேனல் மூடல்.
- **Status after a colon** ("Proxy: enabled"): the neutral past-participle noun, which fits any subject:
  இயக்கப்பட்டது / முடக்கப்பட்டது / உறுதிப்படுத்தப்படாதது / உறையவைக்கப்பட்டது / செலுத்தப்பட்டது.
- **Punctuation**: as in the source (Tamil uses the Latin . : ? ! …).
- **Latin letters, never translated**: sat, sats, BTC, mBTC, msat, Electrum, Tor, LNURL, PSBT, BOLT11, BOLT-08,
  xpub, SegWit, CPFP, RBF, HTLC, CSV, Nostr, PIN, Wi-Fi, TrustedCoin, Google Authenticator, Mempool (fee method),
  ETA (fee method), OP_RETURN, SIGHASH_*, OpenAlias, CoinJoin, UTXO, BIP39, SLIP39, device names (Ledger,
  Trezor, BitBox02, Digital Bitbox, Jade, KeepKey, Coldcard), the app's own name.
- **Lightning**: stays in Latin letters (the catalog has no Tamil term): Lightning சேனல், Lightning நெட்வொர்க்,
  Lightning இருப்பு. `Bitcoin` as the network/proper name stays Latin (as the catalog writes "Bitcoin
  பரிவர்த்தனைகள்"); "bitcoins" as money in prose = பிட்காயின்.
- **Counts**: two plural forms (n=1 / everything else). The count placeholder is kept in both forms. After a number
  the plural noun: {} பிளாக்குகள், {} உறுதிப்படுத்தல்கள், {} நோட்கள், %1 சேனல்கள், %1 சொற்கள்; singular form:
  {} பிளாக், {} நோட், %1 சேனல்.

| English | Tamil | note |
|---|---|---|
| wallet | வாலட் | usual in Tamil payment apps |
| wallet file | வாலட் கோப்பு | |
| watching-only wallet | பார்வைக்கு மட்டும் வாலட் | |
| multisig wallet | பல-கையொப்ப வாலட் | |
| keystore | கீஸ்டோர் | |
| cosigner | இணை கையொப்பமிடுபவர் | |
| seed | சீட் | "restore from seed" = சீட் மூலம் மீட்டமை |
| seed phrase | சீட் சொற்றொடர் | |
| seed word(s) | சொல் / சொற்கள் | |
| passphrase | கடவுச்சொற்றொடர் | |
| password | கடவுச்சொல் | |
| private key | தனிப்பட்ட சாவி | |
| public key / pubkey | பொதுச் சாவி | |
| master key | முதன்மைச் சாவி | |
| derivation path | டெரிவேஷன் பாதை | |
| script type | ஸ்கிரிப்ட் வகை | |
| address | முகவரி | catalog |
| receive addresses | பெறும் முகவரிகள் | user's own |
| change (output) | மீதி (மீதி வெளியீடு) | |
| coin(s) | நாணயம் / நாணயங்கள் | |
| transaction | பரிவர்த்தனை | catalog |
| transaction history | பரிவர்த்தனை வரலாறு | |
| local (transaction) | உள்ளூர் | not broadcast |
| child / parent transaction | குழந்தை / பெற்றோர் பரிவர்த்தனை | |
| funding transaction | நிதியளிப்பு பரிவர்த்தனை | |
| claim / refund transaction | கோரல் / பணத்திரும்பல் பரிவர்த்தனை | |
| commitment transaction | கமிட்மென்ட் பரிவர்த்தனை | |
| pair / not paired (hardware device) | ஜோடியாக்கு / ஜோடியாக்கப்படவில்லை | BR-666: «இணை…» also reads «connect» («இணைக்கப்படவில்லை» came back «not connected»); «reconnect» stays «மறுபடி இணை» |
| input / output | உள்ளீடு / வெளியீடு | |
| confirmation | உறுதிப்படுத்தல் | |
| confirmed | உறுதிப்படுத்தப்பட்டது | |
| unconfirmed | உறுதிப்படுத்தப்படாதது | not yet in a block |
| not verified (SPV) | சரிபார்க்கப்படவில்லை | not "unconfirmed" |
| block | பிளாக் | |
| block header | பிளாக் தலைப்பு | |
| blockchain | பிளாக்செயின் | |
| fork / chain split | கிளைப்பிரிவு (fork) / செயின் பிளவு | |
| mempool | mempool | Latin |
| balance | இருப்பு தொகை (in compounds: இருப்பு) | catalog |
| amount | தொகை | catalog |
| frozen | உறையவைக்கப்பட்டது | by the user; not "disabled" |
| Freeze / Unfreeze | உறையவை / உறைநிலை நீக்கு | buttons |
| on-chain | ஆன்-செயின் | |
| Lightning | Lightning | Latin |
| Lightning Network | Lightning நெட்வொர்க் | |
| map of the Lightning Network | Lightning நெட்வொர்க் வரைபடம் | |
| channel | சேனல் | |
| open channel | சேனலைத் திற (button) / சேனல் திறப்பு (label) | |
| close channel | சேனலை மூடு (button) / சேனல் மூடல் (label) | |
| force-close | கட்டாயமாக மூடு / கட்டாய மூடல் | |
| request force-close | கட்டாய மூடலைக் கோரு | |
| cooperative close | கூட்டு மூடல் | |
| delete channel | சேனலை நீக்கு | |
| channel backup | சேனல் காப்புப்பிரதி | |
| static channel backup | நிலையான சேனல் காப்புப்பிரதி | |
| capacity | திறன் | |
| liquidity | லிக்விடிட்டி | |
| can send / can receive | அனுப்பக்கூடியது / பெறக்கூடியது | |
| reserve | இருப்பு ஒதுக்கீடு | |
| dust / dust limit | டஸ்ட் / டஸ்ட் வரம்பு | |
| node | நோட் | |
| node ID | நோட் ஐடி | |
| remote node | தொலை நோட் | |
| peer | பியர் | |
| counterparty | எதிர்த்தரப்பு | |
| route / routing | வழித்தடம் / வழிச்செலுத்தல் | |
| trampoline routing | டிராம்போலின் வழிச்செலுத்தல் | |
| trampoline node | டிராம்போலின் நோட் | |
| gossip | காசிப் | in prose (local routing data): "உள்ளூர் வழிச்செலுத்தல் (காசிப்)"; the label `Gossip` (Network page, home chip) = "நெட்வொர்க் வரைபடம்" (network map), its value line "நெட்வொர்க் வரைபடம் %1%" |
| swap | ஸ்வாப் | |
| submarine swap | சப்மரைன் ஸ்வாப் | |
| Submarine Payments | சப்மரைன் கட்டணங்கள் | |
| swap provider | ஸ்வாப் வழங்குநர் | |
| fee | கட்டணம் | catalog |
| fee rate / feerate | கட்டண விகிதம் | sat/vB, not an exchange rate |
| mining fee | மைனிங் கட்டணம் | |
| channel fees / fees (of a channel, money sheets) | சேனல் கட்டணச் செலவு / கட்டணச் செலவு | BR-189: «fees %1» = «கட்டணச் செலவு %1», «− channel fees» = «− சேனல் கட்டணச் செலவு»; a payment on the same sheet = பணப்பரிமாற்றம், never கட்டணம்: «Limit per payment» = «ஒரு பணப்பரிமாற்றத்துக்கான வரம்பு» |
| relay fee | ரிலே கட்டணம் | |
| bump fee | கட்டணத்தை உயர்த்து | |
| historic rates | வரலாற்று மாற்று விகிதங்கள் | fiat exchange rates |
| invoice | விலைப்பட்டியல் | |
| offer (BOLT12) | ஆஃபர் | BOLT12 offer (BR-631), a loan word like வாலட், நோட், சேனல்; «Lightning ஆஃபர்», «ஆஃபர் செலுத்துதல்»; not «சலுகை» (discount), not «விலைப்பட்டியல்» |
| payment request | கட்டணக் கோரிக்கை | |
| paid / unpaid | செலுத்தப்பட்டது / செலுத்தப்படவில்லை | statuses |
| expired / expires / expiry | காலாவதியானது / காலாவதியாகும் / காலாவதி | |
| pay | செலுத்து | |
| send / receive | அனுப்பு / பெறு | |
| broadcast | ஒளிபரப்பு | |
| sign / signed / unsigned | கையொப்பமிடு / கையொப்பமிடப்பட்டது / கையொப்பமிடப்படாதது | |
| partially signed | பகுதியாகக் கையொப்பமிடப்பட்டது | |
| sweep | ஸ்வீப் செய் | prose "counterparty can sweep the funds" = நிதியை எடுத்துக்கொள்ள |
| label | லேபிள் | |
| settings / preferences | அமைப்புகள் | |
| enabled / disabled | இயக்கப்பட்டது / முடக்கப்பட்டது | |
| server | சர்வர் | |
| history server | வரலாற்று சர்வர் | |
| proxy | ப்ராக்ஸி | |
| relay (Nostr) | ரிலே | |
| hardware device | வன்பொருள் சாதனம் | |
| firmware | ஃபர்ம்வேர் | |
| log | பதிவு | |
| plugin | செருகுநிரல் | |
| QR code | QR குறியீடு | |
| mnemonic share (SLIP39) | பங்கு | |
| two-factor authentication | இரு-காரணி அங்கீகாரம் | |
| block explorer | பிளாக் எக்ஸ்ப்ளோரர் | |
| preimage | ப்ரீஇமேஜ் | |
| Manual (fee method) | கைமுறை | set by hand |
| Never (expiry) | ஒருபோதும் இல்லை | |
| password strength Weak/Medium/Strong/Very Strong | பலவீனம் / நடுத்தரம் / வலுவானது / மிக வலுவானது | |
| Copy / Paste / Cut | நகலெடு / ஒட்டு / வெட்டு | |
| Success | வெற்றி | |
| Error / Warning | பிழை / எச்சரிக்கை | |
| offline / online | ஆஃப்லைன் / ஆன்லைன் | |
| connected / disconnected | இணைக்கப்பட்டது / துண்டிக்கப்பட்டது | |
| payment (the act/money moved) | பணம் செலுத்துதல் / பணப்பரிமாற்றம் | not கட்டணம் alone (= fee); "Payment sent" = பணம் செலுத்தப்பட்டது |
| payment hash | பணப்பரிமாற்ற ஹாஷ் | |
| just-in-time channel | உடனடிச் சேனல் | |
| currency / fiat currency | செலாவணி / ஃபியட் செலாவணி | not நாணயம் (= coin) |
| Connect (button) | இணை | Open channel → Connect = சேனலைத் திற → இணை |
| connect string | இணைப்புச் சரம் | |
| withdraw (LNURL) | திரும்பப்பெறு | |
| incoming / inbound liquidity | உள்வரும் லிக்விடிட்டி | |
| Unlock (wallet) | பூட்டைத் திற | |
| custom word(s) (seed extension) | தனிப்பயன் சொல்/சொற்கள் | |
| seed extension | சீட் நீட்டிப்பு | |
| master public / private key | முதன்மைப் பொதுச் சாவி / முதன்மைத் தனிப்பட்ட சாவி | |
| legacy / native / wrapped segwit | லெகசி / நேட்டிவ் segwit / உறையிடப்பட்ட segwit | script types |
| Back / Next / Finish | பின்செல் / அடுத்து / முடி | wizard buttons |
| billing (TrustedCoin) | பில்லிங் | |
| mine (output tag) | என்னுடையது | |
| Max Forward / Max Reverse (swap) | அதிகபட்ச நேர் ஸ்வாப் / அதிகபட்ச தலைகீழ் ஸ்வாப் | |
| Text size / As on the phone / %1 % (Settings › Appearance) | உரை அளவு / ஃபோனில் உள்ளபடி / %1% | no space before %: "125%" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | ஐகான் தீம் / அம்பர் இழை / பின்னிய கோடு / ரிப்பன் / திட நிழலுரு / தினமும் புதிய தீம் | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | முழுப் பதிவுக் கோப்பைப் பகிர் | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
