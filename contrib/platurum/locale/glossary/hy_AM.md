# Armenian glossary (hy_AM)

The rules for every language are in `STYLE.md` next to this file. This file holds the decisions for Armenian.
Basis: Electrum's existing Armenian catalog (small, about 200 entries). Where its term is wrong or misleading, the
note says so and the new strings use the term given here.

## House decisions

- **Address**: polite «Դուք / Ձեր», written in lower case inside a sentence («ձեր դրամապանակը»), as the catalog does
  («ձեր դրամապանակի բանալիները»). Instructions in sentences: polite imperative in «-եք»
  («Մուտքագրեք», «Ստուգեք», «Պահպանեք»). «Խնդրում ենք ...» where the source says "please" and it sounds natural.
- **Buttons and menu actions**: infinitive, as the catalog does («Ուղարկել», «Պահպանել», «Ջնջել», «Փակել»,
  «Ներմուծել»). **Titles and labels**: a noun («Կարգավորումներ», «Պատմություն», «Հաշվեկշիռ»).
  Sentence case, not the catalog's Title Case («Փոխել գաղտնաբառը», not «Փոխել Գաղտնաբառը»).
- **Status after a colon**: a participle or a short noun phrase that fits any subject («Պրոքսի: միացված»,
  «Չհաստատված», «Միացված է»). Armenian has no grammatical gender, so one form fits all.
- **Punctuation**: the full stop is the Armenian «։» (U+0589). The colon is ASCII «:» (not «․»), the question mark
  is ASCII «?» at the end of the sentence (no «՞» inside the word), «!» ASCII; ellipsis as in the source («...»).
  Quotes «...». Dash in a sentence « — ».
- **Latin letters stay**: units `sat`, `sats`, `BTC`, `mBTC`, `msat`; names Lightning, Electrum, Tor, LNURL, PSBT,
  BOLT11, xpub, SegWit, CPFP, RBF, HTLC, UTXO, Nostr, BIP39, SLIP39, OpenAlias, Wi-Fi, PIN, QR, mempool, gossip;
  the app's name (Platurum) is never translated. The catalog never translates Lightning: «Lightning ալիք»,
  «Lightning ցանց», «Lightning հաշիվ-ֆակտուրա».
- **Plural forms** (formula n > 1: form 0 = 0 and 1, form 1 = 2 and more): an Armenian noun after a numeral stays in
  the singular («5 բլոկ», «3 գործարք»), so both forms are usually the same text, each with its placeholder.
- Bitcoin as a coin: «բիթքոյն» (catalog «Բիթքոյն»).

## Terms

| English | Armenian | note |
|---|---|---|
| wallet | դրամապանակ | catalog |
| watching-only wallet | միայն դիտման դրամապանակ | catalog «միայն դիտել» |
| channel | ալիք | Lightning channel = «Lightning ալիք» |
| channel backup | ալիքի պահուստային պատճեն | |
| static backup | ստատիկ պահուստային պատճեն | |
| open channel (button) | Բացել ալիք | history label «Open channel» = «Ալիքի բացում» |
| close channel (button) | Փակել ալիքը | history label (lnworker) = «Ալիքի փակում» |
| force-close | հարկադիր փակել / հարկադիր փակում | |
| cooperative close | համաձայնեցված փակում | |
| fee | վճար | catalog «Վճար» |
| mining fee | մայնինգի վճար | |
| channel fees / fees (of a channel, money sheets) | ալիքի միջնորդավճար(ներ) / միջնորդավճար | BR-189: NOT «ալիքի վճար» — վճար reads both «fee» and «payment»; «fees %1» = «միջնորդավճար %1», «− channel fees» = «− ալիքի միջնորդավճարներ»; a payment on the same sheet = վճարում |
| network fee | ցանցային միջնորդավճար | BR-438: NOT «ցանցային վճար» — վճար reads both «fee» and «payment» (as BR-189); «Network fee.» = «Ցանցային միջնորդավճար։» |
| fee rate / feerate | վճարի դրույք | sat/vB, not an exchange rate |
| Fixed rate (fee picker) | Ֆիքսված դրույք | a fee rate |
| exchange rate / FX rate | փոխարժեք | Historic rates = պատմական փոխարժեքներ |
| bump fee / increase fee | Բարձրացնել վճարը | catalog «Increase fee»; catalog «Bump Fee» = «Հարված վճարին» is a literal error, do not reuse |
| Child pays for parent | Հետնորդը վճարում է ծնողի համար | catalog; CPFP stays Latin |
| invoice | հաշիվ-ֆակտուրա | catalog «Հաշիվ-ֆակտուրաներ» |
| offer (BOLT12) | առաջարկ | BOLT12 offer (BR-631); «Lightning առաջարկ», «Առաջարկի վճարում»; not «հաշիվ-ֆակտուրա» |
| payment request | վճարման հարցում | |
| request (receive) | հարցում | |
| seed | սերմ | catalog «BIP39 սերմ» |
| seed phrase | սերմային արտահայտություն | |
| passphrase | գաղտնի արտահայտություն | catalog uses «Գաղտնաբառ» for both; a passphrase is not the password |
| password | գաղտնաբառ | catalog |
| PIN | PIN կոդ | |
| node | հանգույց | already in this app's catalog |
| node id | հանգույցի ID | |
| remote node | հեռավոր հանգույց | |
| peer | գործընկեր | Lightning peer = Lightning գործընկեր |
| counterparty (channel) | ալիքի մյուս կողմ | |
| swap | փոխանակում | |
| submarine swap | սաբմարին փոխանակում | Submarine Payments = Սաբմարին վճարումներ |
| reverse submarine swap | հակադարձ սաբմարին փոխանակում | |
| swap provider | փոխանակման մատակարար | |
| address | հասցե | catalog |
| receive addresses | ստացման հասցեներ | the user's own |
| transaction | գործարք | catalog; tx = գործարք |
| Transaction ID | Գործարքի ID | catalog «Փոխանցման ID» kept only where it exists |
| funding transaction | ֆինանսավորման գործարք | |
| claim transaction | պահանջման գործարք | |
| refund transaction | վերադարձի գործարք | |
| commitment transaction | պարտավորության գործարք | |
| local transaction / Local | տեղային գործարք / Տեղային | not yet broadcast |
| confirmation | հաստատում | |
| confirmed | հաստատված | |
| unconfirmed | չհաստատված | not yet in a block |
| Not verified | Չստուգված | SPV, not "not confirmed" |
| block | բլոկ | |
| blockchain | բլոկչայն | catalog spelling |
| mempool | mempool | Latin |
| frozen | սառեցված | deliberately frozen by the user |
| Freeze / Unfreeze | Սառեցնել / Ապասառեցնել | buttons |
| balance | հաշվեկշիռ | catalog |
| amount | գումար | catalog «Գումարի չափը» for the label |
| funds | միջոցներ | |
| coins | մետաղադրամներ | UTXOs |
| on-chain | շղթայական (adj.), շղթայում (adv.) | «շղթայական գործարք», «միջոցները կուղարկվեն շղթայում» |
| capacity | թողունակություն | |
| liquidity | իրացվելիություն | |
| can send / can receive | Կարող եք ուղարկել / Կարող եք ստանալ | |
| server | սերվեր | catalog |
| proxy | պրոքսի | |
| gossip | gossip (տեղային երթուղավորում) | Latin as a name |
| trampoline | տրամպլին | trampoline routing = տրամպլին երթուղավորում |
| route / routing | երթուղի / երթուղավորում | |
| network map / graph | ցանցի քարտեզ / ցանցի գրաֆ | |
| keystore | բանալիների պահոց | |
| cosigner | համաստորագրող | |
| multisig | բազմաստորագրային | |
| master key | գլխավոր բանալի | |
| private key | մասնավոր բանալի | catalog |
| public key | բաց բանալի | catalog |
| derivation path | ածանցման ուղի | |
| script type | սկրիպտի տեսակ | |
| input / output | մուտք / ելք | catalog «Մուտքագրումներ / Արդյունքներ» is wrong, do not reuse |
| change (output) | մնացորդ | change output = մնացորդի ելք |
| dust | փոշի | |
| label | պիտակ | catalog |
| settings / preferences | կարգավորումներ | catalog |
| enabled / disabled | միացված / անջատված | statuses |
| Enable / Disable | Միացնել / Անջատել | buttons |
| broadcast | հեռարձակել | catalog button «Broadcast» = «Ուղարկել»; in sentences «հեռարձակել» to keep it apart from Send |
| sign / signed / unsigned | ստորագրել / ստորագրված / չստորագրված | catalog «Sign» = «Նշան» is wrong (a noun "mark") |
| verify | ստուգել | catalog |
| sweep | հավաքել | catalog |
| send / receive / pay | ուղարկել / ստանալ / վճարել | catalog |
| Paid / Unpaid | Վճարված / Չվճարված | invoice statuses |
| Expired / Expiry | Լրացել է / Ժամկետ | catalog «Expired» |
| Cancel | Չեղարկել | catalog «Մերժում» means "rejection", do not reuse |
| OK | Լավ | catalog |
| Copy / Paste | Պատճենել / Տեղադրել | buttons |
| Delete / Remove | Ջնջել / Հեռացնել | |
| Edit | Խմբագրել | |
| Error / Warning | Սխալ / Զգուշացում | catalog |
| Success | Հաջողություն | catalog |
| Connected / Disconnected | Միացված է / Անջատված է | |
| hardware device | ապարատային սարք | |
| firmware | միկրոծրագիր | |
| plugin | փլագին | catalog |
| log | մատյան | log file = մատյանի ֆայլ |
| crash report / bug report | սխալի հաշվետվություն | |
| relay (Nostr) | ռելե | |
| two-factor authentication | երկգործոն նույնականացում | |
| share (SLIP39) | բաժին | |
| mnemonic | մնեմոնիկ | |
| block explorer | բլոկների զննիչ | |
| fiat | ֆիատ | catalog |
| capital gains | կապիտալ շահույթ | |
| reserve | պահուստ | |
| preimage | նախապատկեր | |
| revoked state | չեղարկված վիճակ | |
| ETA / Mempool (fee methods) | Ըստ ժամանակի / Mempool | Manual = Ձեռքով |
| Target (fee) | Նպատակ | confirmation target |
| locktime | locktime (կողպման ժամանակ) | |
| sighash | sighash | Latin |
| Ok (button) | Լավ | same as OK |
| Paste / Scan / Share (buttons) | Տեղադրել / Սկանավորել / Կիսվել | scan hints and tooltips: imperative «Սկանավորեք ...» |
| Copied! | Պատճենված է! | |
| Unmatured | Չհասունացած | coinbase not yet mature |
| On-chain (label/tag) | Շղթայական | Onchain address = Շղթայական հասցե |
| just-in-time channel | վճարման պահին բացվող ալիք | |
| outpoint | ելք (outpoint) | Funding Outpoint = Ֆինանսավորման ելք (outpoint) |
| Backup (button, channel) | Պահուստային պատճեն | |
| Strength (password) | Ամրություն | Weak / Medium / Strong = Թույլ / Միջին / Ուժեղ |
| Light / Dark / System (theme) | Բաց / Մուգ / Համակարգային | |
| watch-only | միայն դիտման | |
| seed extension / custom words | սերմի ընդլայնում / հատուկ բառեր | |
| legacy / wrapped / native segwit | ժառանգական / փաթեթավորված / բնիկ segwit | |
| Discard (PSBT) | Անտեսել | |
| Wallet details | Դրամապանակի մանրամասներ | |
| Text size / As on the phone / %1 % (Settings › Appearance) | Տեքստի չափը / Ինչպես հեռախոսում / %1% | no space before %: "125%" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Պատկերակների թեմա / Սաթե թել / Հյուսված գիծ / Ժապավեն / Հոծ ուրվագիծ / Ամեն օր նոր թեմա | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Կիսվել մատյանի ամբողջական ֆայլով | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
