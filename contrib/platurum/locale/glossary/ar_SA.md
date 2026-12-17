# المسرد العربي (ar_SA)

Общие правила для всех языков — в `STYLE.md` рядом. Этот файл — решения для арабского; все партии ar_SA следуют ему.
Основа — сложившийся арабский каталог Electrum; где его термин неверен или в нём разнобой, это сказано в заметке.

## Решения

- **Обращение — «ты» мужского рода, ед. ч.**, как в каталоге Electrum: «تحقق دائمًا…», «إذا فقدتَ ملفَّ محفظتك»,
  «أدخل», «حدد». В длинных просьбах допустимо безличное «يُرجى + مصدر» («يُرجى الانتظار...»).
- **Кнопки и пункты меню — отглагольное имя (مصدر)**, как большинство пунктов каталога: «إغلاق», «زيادة الرسوم»,
  «حفظ نسخة احتياطية», «حذف الفواتير», «إرسال», «توقيع». Старые повелительные «وقع», «ارسل», «حمل حوالة» не повторять.
  **Заголовки экранов** — существительное с артиклем: «الإعدادات», «القنوات», «العناوين».
- **Статус после двоеточия — мужской род ед. ч. (нейтральная форма)**: «الوكيل: مفعّل», «معطّل», «مجمّد», «غير مؤكد»,
  «متصل». Согласование по роду — только когда подлежащее названо в той же строке («الحوالة مؤكدة»).
- **Латиницей остаются**: `sat`, `sats`, `BTC`, `mBTC`, `msat`; Lightning, Electrum, Tor, LNURL, PSBT, BOLT11, xpub,
  SegWit, CPFP, RBF, HTLC, UTXO, CSV, Nostr, BIP39; название приложения — никогда не переводится.
  Lightning ставится после слова, без артикля: «قناة Lightning», «شبكة Lightning», «فاتورة Lightning».
  (Каталог однажды пишет «شبكة البرق» — не повторять.) Bitcoin как монета — «بيتكوين».
- **Цифры — западные (0–9)**, как в каталоге («10 دقائق»): числа подставляет код.
- **Пунктуация**: вопрос — «؟», запятая — «،», точка — «.», многоточие — как в источнике (`...` или `…`).
- **Множественное число (6 форм)**: 0 → `{} كتلة` (ед. ч.); 1 → «كتلة واحدة» (число можно опустить); 2 → двойственное
  «كتلتان / كتلتين» (число можно опустить); 3–10 → мн. ч. «{} كتل»; 11–99 → ед. ч. винит. «{} كتلة / {} يومًا»;
  100, 101, 102… → ед. ч. «{} كتلة / {} يوم». Если число приклеивает код снаружи (`numtx + ' ' + tx`), форма для 2 всё
  равно двойственная.
- Без «من فضلك» там, где без него естественно; «يُرجى …» — для вежливой просьбы.

## المصطلحات

| English | العربية | note |
|---|---|---|
| wallet | محفظة | «محفظتك» |
| wallet file | ملف المحفظة | как в каталоге |
| watching-only wallet | محفظة للمشاهدة فقط | каталог: «مشاهدة فقط», «قابلة للمشاهدة فقط» |
| keystore | مخزن المفاتيح | |
| master public key | المفتاح العام الرئيسي (xpub) | |
| private key | المفتاح الخاص | |
| cosigner | شريك التوقيع | как в каталоге |
| multisig | متعددة التواقيع | «محفظة متعددة التواقيع», как в каталоге |
| seed | عبارة الاسترداد | как в каталоге |
| passphrase | العبارة السرية | как в каталоге («ادخل عبارة سرية») |
| password | كلمة المرور | как в каталоге |
| PIN | رمز PIN | |
| address | عنوان | как в каталоге |
| receiving / change address | عنوان الاستلام / عنوان الفكة | |
| transaction | حوالة (мн. ч. حوالات) | так большинство строк каталога («رقم تعريف الحوالة», «إلغاء الحوالة»); «معاملة» в 3 новых строках и «التحويلات» на вкладке — разнобой, не повторять |
| transaction ID | رقم تعريف الحوالة | как в каталоге |
| input / output | المدخل / المخرج | «مخرج غير منفَق (UTXO)», как в каталоге |
| parent / child transaction | الحوالة الأصلية / الحوالة الفرعية | каталог: «الفرع يدفع للأصل», «للحوالة الاصلية» |
| confirmation | تأكيد (мн. ч. تأكيدات) | «{} تأكيدات», «{} تأكيدًا» |
| confirmed / unconfirmed | مؤكد / غير مؤكد | статус — мужской род |
| mined (tx) | أُدرجت في كتلة | не «عُدِّنت» |
| local (tx) | محلية | транзакция есть только в кошельке, не отправлена в сеть |
| block | كتلة (мн. ч. كتل) | как в каталоге («ارتفاع الكتلة») |
| blockchain | سلسلة الكتل | как в каталоге |
| block explorer | مستكشف الكتل | как в каталоге |
| mempool | مجمّع الحوالات غير المؤكدة | коротко «المجمّع» в подписях |
| broadcast | بثّ إلى الشبكة; кнопка «بثّ» | каталог: «بُثَّت معاملة تمويل قناتك إلى الشبكة»; старое «ارسل» путает с send |
| sign / signed | توقيع / تم التوقيع | как в каталоге |
| sign message | توقيع رسالة | как в каталоге |
| fee | الرسوم | как в каталоге |
| fee rate | معدّل الرسوم | ставка (sat/vB) ≠ сумма комиссии |
| mining fee | رسوم التعدين | |
| bump fee | زيادة الرسوم | как в каталоге |
| cancel transaction | إلغاء الحوالة | как в каталоге |
| sweep (private keys) | سحب الأموال من المفاتيح الخاصة | каталог «&استيراد» — неверно (import — другое) |
| sweep (funds) | سحب (الأموال) | |
| freeze / unfreeze | تجميد / إلغاء التجميد | кнопки |
| frozen | مجمّد | статус; как в каталоге («العنوان مجمد») |
| coin (UTXO) | عملة (UTXO) | |
| balance | الرصيد | как в каталоге |
| amount | المبلغ | |
| on-chain | على سلسلة الكتل | как в каталоге |
| Lightning | Lightning | «عبر Lightning» |
| channel | قناة (мн. ч. قنوات) | как в каталоге |
| open / close a channel | فتح / إغلاق قناة | |
| force-close | إغلاق قسري; «أغلقتَ القناة قسرًا» | |
| cooperative close | إغلاق تعاوني | |
| channel backup | النسخة الاحتياطية للقناة | каталог: «نسخة احتياطية» |
| static channel backup | نسخة احتياطية ثابتة للقناة | |
| funding transaction | حوالة التمويل | каталог: «معاملة تمويل قناتك» — термин транзакции унифицирован |
| claim transaction | حوالة المطالبة | |
| capacity | السعة | каталог «قوة الذاكرة» — неверно |
| liquidity (inbound / outbound) | السيولة (الواردة / الصادرة) | |
| can send / can receive | يمكن الإرسال / يمكن الاستلام | |
| node | عقدة (мн. ч. عُقد) | |
| node id | معرّف العقدة | |
| node alias | الاسم المستعار للعقدة | |
| peer | نظير (мн. ч. نظراء) | «%1 نظراء» |
| remote peer / channel peer | الطرف الآخر في القناة | |
| gossip / network graph | خريطة شبكة Lightning | приложение само называет её «network map» |
| route / routing | مسار / توجيه | |
| trampoline / trampoline routing | عقدة ترامبولين / توجيه الترامبولين | |
| swap | مبادلة | |
| submarine swap | مبادلة غوّاصة | |
| reverse / forward swap | مبادلة عكسية / مبادلة أمامية | |
| invoice | فاتورة (мн. ч. فواتير) | как в каталоге |
| offer (BOLT12) | عرض | BOLT12 offer (BR-631); plural «عروض»; «عرض Lightning», «دفع عرض»; not «فاتورة» |
| payment request | طلب الدفع | как в каталоге |
| payment | دفعة (мн. ч. مدفوعات) | |
| pay / paid / unpaid | دفع / مدفوع / غير مدفوع | |
| expires / expired / expiry | تنتهي صلاحيته / انتهت الصلاحية / مدة الصلاحية | каталог: «انتهت صلاحية طلب الدفع» |
| preimage / payment hash | الصورة المسبقة / تجزئة الدفعة | |
| HTLC | HTLC; мн. ч. «عقود HTLC» | |
| recipient | المستلم | как в каталоге |
| description / label | الوصف / التسمية | |
| history | السجل | |
| send / receive | إرسال / استلام | |
| server | خادم | как в каталоге |
| proxy | الوكيل | «الوكيل: مفعّل» |
| network | الشبكة | как в каталоге |
| connected / not connected / offline | متصل / غير متصل / غير متصل بالإنترنت | |
| synchronizing | جارٍ المزامنة | |
| settings | الإعدادات | каталог «إعدادات» без артикля — заголовок с артиклем |
| enabled / disabled | مفعّل / معطّل | статус; каталог «مفعل» |
| enable / disable (button) | تفعيل / تعطيل | |
| backup | نسخة احتياطية | как в каталоге |
| export / import | تصدير / استيراد | |
| delete / remove | حذف / إزالة | |
| copy / paste / share | نسخ / لصق / مشاركة | |
| hardware wallet | محفظة أجهزة | |
| QR code | رمز QR | |
| second / minute / hour / day / month / year | ثانية / دقيقة / ساعة / يوم / شهر / سنة | мн. ч.: ثوانٍ، دقائق، ساعات، أيام، أشهر، سنوات |
| character (text) | حرف (мн. ч. أحرف) | |
| word (seed) | كلمة (мн. ч. كلمات) | |
| Ok (button) | حسنًا | |
| Paste / Scan (buttons) | لصق / مسح ضوئي | «مسح رمز QR», «امسح …» в подсказках |
| Copied! | تم النسخ! | |
| sweep (button / menu) | سحب / سحب... ; «سحب الأموال من المفاتيح» | |
| short channel ID / SCID alias | المعرّف المختصر للقناة / اسم SCID المستعار | |
| initiator (channel) | المُبادِر | |
| funding outpoint | مخرج التمويل | |
| just-in-time channel | قناة فورية | |
| chain tips | رؤوس السلسلة | |
| Gossip (row label) | خريطة الشبكة | |
| ETA / Mempool / Manual (fee methods) | الوقت المتوقع / المجمّع / يدوي | |
| seed extension / custom words | امتداد عبارة الاسترداد / كلمات مخصصة | |
| mine / swap / accounting / reserve / billing (tx in/out tags) | لي / مبادلة / محاسبة / احتياطي / فوترة | |
| password strength Very Strong | قوي جدًا | к строке ниже (мужской род) |
| derivation path / prefix | مسار الاشتقاق / بادئة الاشتقاق | |
| 2FA | المصادقة الثنائية | |
| fee method FIXED / Feerate / ETA / Mempool | ثابت / معدّل الرسوم / الوقت المتوقع / المجمّع | названия методов комиссии |
| from tip (mempool depth) | من قمة المجمّع | «{} من قمة المجمّع» |
| submarine payments | المدفوعات الغوّاصة | |
| claim / refund transaction | حوالة المطالبة / حوالة إعادة الأموال | «استرداد» занято под seed |
| sweep transaction | حوالة السحب | |
| commitment transaction | حوالة الالتزام | |
| change (coins) | الفكة | «عناوين الفكة», «إرسال الفكة إلى Lightning» |
| relay fee | رسوم الترحيل | |
| dust | الغبار | «مخرجات الغبار», «حد الغبار» |
| plugin (third-party) | إضافة (мн. ч. إضافات) | |
| firmware | البرنامج الثابت | |
| pair / pairing (device) | الاقتران | |
| Nostr relay | مرحّل Nostr (мн. ч. مرحّلات) | |
| swap provider | مزوّد المبادلة | |
| block headers | ترويسات الكتل | |
| fork / chain split | تفرّع / انقسام السلسلة | |
| history server | خادم السجل | |
| unmatured | غير ناضج | coinbase-монеты |
| local (tx) status | محلية | «محلية (مستقبلية: {})» |
| unsigned / partially signed | غير موقّع / موقّع جزئيًا | статус, мужской род |
| not verified | غير متحقق منه | SPV, не «غير مؤكد» |
| forwarding (history label) | تمرير | пересылка чужого платежа |
| preserve / decrease payment (bump) | الحفاظ على الدفعة / تخفيض الدفعة | стратегии повышения комиссии |
| script type / derivation path | نوع النص البرمجي / مسار الاشتقاق | |
| locktime | وقت القفل | |
| two-factor authentication | المصادقة الثنائية | |
| SLIP39 share | جزء (мн. ч. أجزاء) | |
| {} ago / in {} | منذ {} / بعد {} | |
| password strength Weak / Medium / Strong | ضعيف / متوسط / قوي | |
| Text size / As on the phone / %1 % (Settings › Appearance) | حجم النص / كما في الهاتف / %1٪ | Arabic percent sign ٪ (U+066A) after Latin digits, no space: "125٪" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | سمة الأيقونات / الخصلة الكهرمانية / الخط المضفور / الشريط / الظل المصمت / سمة جديدة كل يوم | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | مشاركة ملف السجل الكامل | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
