# واژه‌نامهٔ فارسی (fa_IR)

General rules for every language are in `STYLE.md` next to this file. This file holds the decisions for Persian; every
fa_IR batch follows it. The base is Electrum's existing Persian catalog (small, ~330 strings, and inconsistent); where
its term is wrong or it has none, the note says so and the usual term of Persian wallet apps is used.

## Decisions

- **Address — polite plural «شما»**, as the catalog does: imperative in the -ید form («انتخاب کنید», «وارد نکنید»,
  «کنترل کنید»). Polite requests: «لطفاً …» + imperative. Questions end with «؟».
- **Buttons and menu items — infinitive / verbal noun**, as the catalog does («لغو», «حذف», «بستن», «اعمال», «کپی»,
  «انتشار»): «ذخیره», «ارسال», «بستن کانال», «افزایش کارمزد». Not the imperative («کانال را ببندید» in the catalog is
  not repeated). **Screen titles** — a noun phrase: «تنظیمات», «کانال‌ها», «جزئیات آدرس».
- **Status after a colon — a neutral adjective / participle** that fits any subject: «پراکسی: فعال», «غیرفعال»,
  «مسدودشده», «تأییدنشده», «متصل». The catalog's past-tense «فعال سازی شد / غیرفعال شد» is not repeated for statuses.
- **Stay in Latin letters**: `sat`, `sats`, `BTC`, `mBTC`, `msat`; Lightning (the catalog never translates it),
  Electrum (the catalog writes «الکتروم» — not repeated, the owner's rule is Latin), Tor, LNURL, PSBT, BOLT11, xpub,
  SegWit, CPFP, RBF, HTLC, UTXO, CSV, Nostr, BIP39, OP_RETURN; the app's own name never changes.
  Lightning goes after the noun as an ezafe complement: «کانال Lightning», «شبکهٔ Lightning», «صورت‌حساب Lightning».
  Bitcoin as the coin / network: «بیت‌کوین».
- **Digits**: as in the source (Western 0–9); numbers put in by the code are Western anyway.
- **Punctuation**: question «؟», comma «،», semicolon «؛», full stop «.», ellipsis as in the source (`...` or `…`).
  Quoted UI names: «…».
- **Plural (2 forms, plural=(n > 1))**: form 0 = n 0 and 1, form 1 = n ≥ 2. A Persian noun after a number stays
  singular («{} بلوک», «{} تراکنش»), so both forms are usually the same text and both keep the count; only verbs and
  pronouns agree where the sentence needs it.
- ZWNJ (U+200C) in «می‌», «‌ها», «‌ای», compounds like «تأییدنشده» are written closed or with ZWNJ, never with a space
  that breaks the word in two.

## Terms

| English | Persian (Farsi) | note |
|---|---|---|
| wallet | کیف پول | catalog |
| wallet file | فایل کیف پول | catalog |
| watching-only wallet | کیف پول فقط‌مشاهده‌ای | |
| keystore | مخزن کلید | |
| cosigner | هم‌امضاکننده | catalog «شریک» (too vague) |
| multisig | چندامضایی | catalog «چند امضائی» |
| seed | سید | catalog; «عبارت سید» for "seed phrase" |
| seed word | کلمهٔ سید | |
| passphrase | عبارت عبور | catalog «عبارت عبور (passphrase)» |
| password | گذرواژه | catalog |
| PIN | PIN | catalog |
| master key | کلید اصلی | |
| master public key | کلید عمومی اصلی | |
| private key | کلید خصوصی | catalog |
| public key | کلید عمومی | |
| derivation path | مسیر اشتقاق | catalog |
| script type | نوع اسکریپت | |
| hardware device | دستگاه سخت‌افزاری | |
| firmware | سفت‌افزار | catalog |
| address | آدرس | catalog |
| receive addresses | آدرس‌های دریافت | the user's own |
| change (output) | باقی‌مانده (change) | catalog «باقی‌مانده (change)»; in phrases «خروجی باقی‌مانده» |
| change addresses | آدرس‌های باقی‌مانده | |
| coin / coins | کوین / کوین‌ها | catalog «کوین‌ها» |
| transaction | تراکنش | catalog |
| local transaction | تراکنش محلی | |
| input / output | ورودی / خروجی | catalog |
| funding transaction | تراکنش تأمین | swap / channel funding |
| claim transaction | تراکنش برداشت | swap |
| refund transaction | تراکنش بازپرداخت | |
| commitment transaction | تراکنش تعهد | |
| child / parent transaction | تراکنش فرزند / والد | catalog |
| block | بلوک | catalog |
| block height | ارتفاع بلوک | catalog |
| block header | سرآیند بلوک | |
| blockchain | بلاکچین | catalog |
| mempool | ممپول | |
| confirmation | تأیید | catalog |
| unconfirmed | تأییدنشده | |
| not verified | راستی‌آزمایی‌نشده | SPV; Not verified ≠ Unconfirmed («تأییدنشده») |
| fee | کارمزد | catalog «امکان افزایش کارمزد»; «هزینه» only for costs |
| fee rate / feerate / Rate | نرخ کارمزد | sat/vB, never an exchange rate |
| mining fee | کارمزد استخراج | |
| relay fee | کارمزد رله | |
| Fixed rate | نرخ کارمزد ثابت | fee picker |
| ETA / Mempool / Manual | زمان تخمینی / ممپول / دستی | the three fee methods |
| bump fee | افزایش کارمزد | catalog «امکان افزایش کارمزد»; not «هزینه Bump» |
| CPFP (child pays for parent) | CPFP (پرداخت فرزند برای والد) | |
| historic rates | نرخ‌های تاریخی ارز | fiat exchange rates |
| amount | مقدار | catalog |
| balance | موجودی | catalog |
| frozen | مسدودشده | coins / address / channel frozen by the user |
| Freeze / Unfreeze | مسدود کردن / رفع مسدودی | buttons |
| capacity | ظرفیت | catalog |
| liquidity | نقدینگی | |
| can send / can receive | قابل ارسال / قابل دریافت | labels; catalog «می توان ارسال نمود» not repeated |
| send / receive / pay | ارسال / دریافت / پرداخت | buttons |
| invoice | صورت‌حساب | catalog mixes «فاکتور» and «صورت‌حساب»; one term |
| offer (BOLT12) | پیشنهاد | BOLT12 offer (BR-631); «پیشنهاد Lightning»، «پرداخت پیشنهاد»; not «صورت‌حساب» |
| payment request / request | درخواست پرداخت / درخواست | catalog «درخواست‌ها» |
| Paid / Unpaid | پرداخت‌شده / پرداخت‌نشده | invoice statuses |
| Expired / Expiry / Expires | منقضی‌شده / انقضا / انقضا | label vs status |
| description | شرح | catalog |
| label (tag) | برچسب | catalog |
| contacts | مخاطبین | catalog |
| history | تاریخچه | |
| on-chain | درون‌زنجیره‌ای | label alone: «درون‌زنجیره‌ای» |
| channel | کانال | catalog |
| channel backup | پشتیبان کانال | catalog «پشتیبانی کانال» means "support" — not repeated |
| backup | پشتیبان / نسخهٔ پشتیبان | catalog |
| open channel | باز کردن کانال | |
| close channel | بستن کانال | button; catalog «کانال را ببندید» not repeated |
| force-close | بستن اجباری | |
| node | گره | catalog |
| node id | شناسهٔ گره | |
| peer | همتا | |
| remote node / peer | گره مقابل / همتای مقابل | |
| channel counterparty | طرف مقابل کانال | |
| swap | سواپ | |
| submarine swap | سواپ زیردریایی | |
| reverse submarine swap | سواپ زیردریایی معکوس | |
| Submarine Payments | پرداخت‌های زیردریایی | feature name |
| swap provider | ارائه‌دهندهٔ سواپ | |
| server | سرور | catalog |
| history server | سرور تاریخچه | |
| proxy | پراکسی | |
| gossip | گاسیپ | «مسیریابی محلی (گاسیپ)»; the label `Gossip` (Network page, home chip) = «نقشهٔ شبکه», its value line «نقشهٔ شبکه %1%» |
| trampoline | ترامپولین | «مسیریابی ترامپولین», «گره ترامپولین» |
| routing / route / path | مسیریابی / مسیر / مسیر | |
| map of the Lightning Network | نقشهٔ شبکهٔ Lightning | |
| network graph | گراف شبکه | |
| relay (Nostr) | رله | «رله‌های Nostr» |
| preimage | پیش‌تصویر (preimage) | |
| broadcast | انتشار / منتشر کردن | catalog |
| sign / signed / unsigned | امضا کردن / امضاشده / امضانشده | catalog «امضا» |
| verify | راستی‌آزمایی | |
| sweep | جاروکردن (sweep) | catalog «رفت و برگشت» is wrong |
| dust | غبار (dust) | |
| settings / preferences | تنظیمات | catalog |
| enabled / disabled | فعال / غیرفعال | status |
| Enable / Disable | فعال کردن / غیرفعال کردن | buttons |
| connected / offline | متصل / آفلاین | |
| Show / Hide | نمایش / پنهان کردن | |
| Edit / Save / Cancel / Delete / Copy | ویرایش / ذخیره / لغو / حذف / کپی | catalog |
| QR code | کد QR | catalog «QR کد» |
| plugin | افزونه | catalog |
| two-factor authentication | احراز هویت دومرحله‌ای | |
| log | گزارش (لاگ) | «فایل گزارش» |
| share (SLIP39) | سهم | |
| mnemonic | عبارت یادیار | |
| locktime | قفل زمانی (Locktime) | |
| block explorer | کاوشگر بلاک | |
| Ok (button) | تأیید | dialog button |
| Paste / Share / Scan | چسباندن / اشتراک‌گذاری / اسکن | buttons; verb «بچسبانید» |
| Copied! | کپی شد! | |
| Done (button) | تمام | |
| unmatured | بالغ‌نشده | coinbase not yet spendable |
| seed extension / custom words | گسترش سید / کلمات سفارشی | «افزونه» is plugin — not used |
| cooperative close / local force-close | بستن توافقی / بستن اجباری محلی | |
| short channel ID / SCID alias | شناسهٔ کوتاه کانال / نام مستعار SCID | |
| funding outpoint | خروجی تأمین (outpoint) | |
| just-in-time channel | کانال لحظه‌ای (just-in-time) | |
| Max Forward / Max Reverse (swap) | حداکثر سواپ مستقیم / حداکثر سواپ معکوس | |
| billing (TrustedCoin) | هزینهٔ سرویس | not «صورت‌حساب» (= invoice) |
| OTP / Authenticator secret | کلید مخفی OTP / Authenticator | |
| tx output tags mine / reserve / accounting | مال من / رزرو / حسابداری | |
| n/a (value) | در دسترس نیست | |
| Text size / As on the phone / %1 % (Settings › Appearance) | اندازهٔ متن / مانند گوشی / %1% | no space before %: "125%" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | تم آیکون‌ها / رشتهٔ کهربایی / خط بافته / روبان / سایه‌نمای توپر / هر روز یک تم تازه | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | اشتراک‌گذاری فایل گزارش کامل | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
