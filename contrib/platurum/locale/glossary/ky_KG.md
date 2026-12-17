# Kyrgyz (ky_KG) glossary

Source of terms: Electrum's existing Kyrgyz catalog (upstream `electrum.po`, ~145 strings: Капчык, Транзакция,
Дарек, Баланс, Жеке ачкыч, Сырсөз, Тармак, Seed, Ырастоолор, Сактоо, Жөнөтүү, Өчүрүү, Жокко чыгаруу …).
Most wallet terms are not in it; for those the usual term of Kyrgyz banking / wallet apps is chosen (noted).

## Conventions

- **Addressing the user**: polite "сиз", as the catalog does: "Транзакция файлыңызды тандаңыз",
  "Пароль киргизиңиз", "… өчүрөсүзбү?". Never "сен".
- **Buttons and menu actions**: verbal noun in -уу/-үү/-оо/-öö (infinitive form), as the catalog does:
  "Сактоо", "Жөнөтүү", "Өчүрүү", "Көчүрүү", "Жокко чыгаруу", "Каналды ачуу", "Тоңдуруу". A noun where the
  English is a noun.
- **Titles / labels**: noun phrase, sentence case ("Дарек", "Түйүн ID", "Каналдын сыйымдуулугу").
- **Confirmation questions** ("Sign message?"): passive jussive "…-сынбы?": "Билдирүүгө кол коюлсунбу?",
  "Lightning эсеби төлөнсүнбү?", "Lightning каналы жабылсынбы?".
- **Status after a colon** ("Proxy: enabled"): participle that fits any subject: "күйгүзүлгөн", "өчүрүлгөн",
  "тоңдурулган", "тастыкталбаган", "төлөнгөн", "төлөнбөгөн"; lowercase when the source is lowercase.
- **Progress**: "…-ууда..." as the catalog's "Синхрондоштурууда...": "Туташууда...", "Кол коюлууда...".
- **Numbers + nouns**: Kyrgyz keeps the noun singular after a number ("5 блок", "3 тастыктоо"), so the two plural
  forms (n=1 / other) usually read the same; the count placeholder is kept in both.
- **Suffixes on Latin words / numbers**: with a hyphen, as the catalog does ("Electrum-дан", "QR-коддон"):
  "HTLC-лер", "PSBT-ни", "Tor-го".
- **Never translated, Latin letters**: sat, sats, BTC, mBTC, msat, Electrum, Tor, LNURL, PSBT, BOLT11, xpub,
  SegWit, CPFP, RBF, HTLC, Nostr, UTXO, ETA, PIN, Seed (the catalog keeps "Seed", "Seed түрү"), the app's name.
  **Lightning** stays "Lightning" (the catalog does not translate it); "Lightning Network" = "Lightning тармагы".
- Hardware device names (Ledger, Trezor, BitBox02, Digital Bitbox, Jade, KeepKey, Coldcard) stay as they are.
- "Settings" is "Ырастоолор" in the catalog, so a transaction **confirmation** is "тастыктоо" (never "ырастоо",
  to avoid the clash).

## Terms

| English | Kyrgyz | note |
|---|---|---|
| wallet | капчык | catalog |
| wallet file | капчык файлы | |
| watching-only wallet | байкоо үчүн гана капчык | |
| multisig wallet | multisig капчык | |
| keystore | ачкыч сактагыч | |
| cosigner | кошо кол коюучу | |
| seed | Seed | catalog keeps Latin |
| seed phrase / seed words | Seed сөздөрү | |
| passphrase | кошумча сырсөз | ≠ password |
| password | сырсөз | catalog "Сырсөзү" / "Пароль"; "сырсөз" used |
| private key | жеке ачкыч | catalog |
| public key | ачык ачкыч | |
| master key | мастер-ачкыч | |
| address | дарек | catalog |
| receive addresses | алуу даректери | the user's own |
| transaction | транзакция | catalog |
| parent / child transaction | ата-эне / туунду транзакция | |
| funding transaction | каржылоо транзакциясы | |
| claim transaction | алуу транзакциясы | |
| refund transaction | кайтаруу транзакциясы | |
| input / output | кириш / чыгыш | catalog "Кириштер", "Чыгыштар" |
| change (tx) | кайтарым | |
| dust | чаң | dust limit = чаң чеги |
| confirmation | тастыктоо | see conventions |
| confirm (button) | тастыктоо | |
| unconfirmed | тастыкталбаган | |
| not verified | текшерилбеген | SPV, not "unconfirmed" |
| local (tx) | жергиликтүү | |
| block | блок | |
| mempool | мемпул | fee method label "Мемпул" |
| fee | комиссия | |
| fee rate / feerate | комиссия ченеми | sat/vB, never an exchange rate |
| mining fee | майнинг комиссиясы | |
| relay fee | таратуу комиссиясы | |
| bump fee | комиссияны көтөрүү | |
| Manual (fee method) | кол менен | |
| exchange rate / historic rates | алмашуу курсу / тарыхый курстар | fiat |
| amount | сумма | catalog |
| balance | баланс | catalog |
| funds | каражат | |
| coins | монеталар | |
| frozen | тоңдурулган | |
| Freeze / Unfreeze | Тоңдуруу / Тоңдурууну жоюу | buttons |
| on-chain | ончейн | |
| capacity | сыйымдуулук | |
| liquidity | ликвиддүүлүк | |
| can send / can receive | жөнөтүүгө болот / алууга болот | |
| send / receive / pay | жөнөтүү / алуу / төлөө | catalog "Жөнөтүү" |
| sender / recipient, payee | жөнөтүүчү / алуучу | |
| invoice | эсеп | Lightning invoice = Lightning эсеби |
| offer (BOLT12) | сунуш | BOLT12 offer (BR-631); «Lightning сунушу», «Сунушту төлөө»; not «эсеп», not «оферта» (legal term) |
| payment request | төлөм сурамы | |
| Paid / Unpaid | Төлөнгөн / Төлөнбөгөн | statuses |
| Expired / Expiry / Expires | Мөөнөтү өткөн / Мөөнөтү / Мөөнөтү бүтөт | |
| channel | канал | |
| channel backup | каналдын камдык көчүрмөсү | |
| backup | камдык көчүрмө | |
| open / close a channel | каналды ачуу / жабуу | |
| force-close | мажбурлап жабуу | |
| node | түйүн | |
| node id | түйүн ID | |
| remote node | алыскы түйүн | |
| peer | өнөктөш | "%1 өнөктөш" |
| channel counterparty | каналдагы өнөктөш | |
| swap | своп | |
| submarine swap | submarine своп | |
| Submarine Payments | Submarine төлөмдөр | feature name |
| swap provider | своп провайдери | |
| route / routing | маршрут / маршруттоо | |
| trampoline (routing) | трамплин (маршруттоо) | |
| gossip | gossip (жергиликтүү маршруттоо) | protocol name kept in prose; the label `Gossip` (Network page, home chip) = "Тармак картасы" |
| map / graph of the Lightning Network | Lightning тармагынын картасы / графы | |
| network map | тармак картасы | the label `Gossip` "Тармак картасы", its value line "тармак картасы %1%"; "Тармак картасындагы бир да түйүн …" |
| server | сервер | catalog "Сервери" |
| proxy | прокси | |
| Nostr relay | Nostr релейи | |
| network | тармак | catalog |
| connected / disconnected | туташкан / ажыратылган | |
| offline / online | оффлайн / онлайн | |
| label | белги | |
| settings / preferences | Ырастоолор / Касиеттери | catalog |
| enabled / disabled | күйгүзүлгөн / өчүрүлгөн | status |
| enable / disable | күйгүзүү / өчүрүү | |
| broadcast | таратуу | ≠ send |
| sign / signed / unsigned | кол коюу / кол коюлган / кол коюлбаган | |
| partially signed | жарым-жартылай кол коюлган | |
| sweep | жыйноо | |
| hardware device | аппараттык түзмөк | |
| firmware | микропрограмма | |
| plugin | плагин | |
| log | журнал | |
| delete / remove | өчүрүү | catalog |
| cancel | жокко чыгаруу | catalog |
| error / warning | ката / эскертүү | catalog |
| two-factor authentication | эки факторлуу аутентификация | |
| share (SLIP39) | үлүш | |
| block explorer | блок изилдөөчү | |
| OK / Ok (button) | Жарайт | catalog "OK" |
| Paste / Copy / Copied! | Чаптоо / Көчүрүү / Көчүрүлдү! | app catalog |
| Share | Бөлүшүү | |
| Scan | Сканерлөө | app catalog "сканерлөө" |
| Edit | Түзөтүү | |
| details (page title) | чоо-жайы | "Капчыктын чоо-жайы" |
| More options (tooltip) | Дагы параметрлер | |
| Technical properties | Техникалык касиеттер | |
| derivation path | деривация жолу | app catalog |
| script type | скрипт түрү | app catalog |
| master public / private key | ачык / жеке мастер-ачкыч | xpub / xprv |
| account (BIP39) | эсептик жазуу | ≠ invoice "эсеп" |
| seed extension / custom words | Seed кеңейтүүсү / өз сөздөр | |
| signature | кол тамга | |
| payment hash / preimage | төлөм хэши / прообраз | |
| incoming / inbound liquidity | кирүүчү ликвиддүүлүк | |
| withdraw (LNURL) | акча чыгаруу | app catalog |
| just-in-time channel | ошол замат ачылуучу канал | |
| Cooperative close | Макулдашып жабуу | |
| Unmatured | Жетиле элек | coinbase |
| Initiator | Демилгечи | |
| Max Forward / Max Reverse (swap) | Макс. түз своп / Макс. тескери своп | |
| biometric authentication | биометрикалык аутентификация | |
| in the background | фондо | |
| Are you sure? | Ишенесизби? | |
| Text size / As on the phone / %1 % (Settings › Appearance) | Тексттин өлчөмү / Телефондогудай / %1% | no space before %: "125%" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Белгилердин темасы / Янтарь тарамы / Өрүлгөн сызык / Тасма / Туташ силуэт / Күн сайын жаңы тема | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Толук журнал файлын бөлүшүү | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
| You can send / You can receive (Channels summary) | Жөнөтүүгө болот / Алууга болот | BR-478: the same words as «Can send / Can receive» of Home and the explanation sheet |
