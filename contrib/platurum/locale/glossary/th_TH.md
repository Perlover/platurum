# Glossary: Thai, th_TH

Rules of this language (follow STYLE.md first):

- **Addressing the user**: polite neutral style, as Electrum's existing th_TH catalog does: the user is "คุณ"
  ("your wallet" = กระเป๋าเงินของคุณ); requests begin with "โปรด" (โปรดรอสักครู่, โปรดป้อนรหัสผ่านของคุณ). No
  gendered particles (ครับ/ค่ะ) anywhere.
- **Buttons and menu items**: a bare verb phrase, as the catalog does: คัดลอก, ลบ, ปิด, ยกเลิก, แช่แข็ง, ปลดแช่แข็ง,
  บันทึก, แชร์, สแกน, วาง, นำเข้า. OK = ตกลง. "..." on a button stays ("ชำระเงิน..."). Titles and labels are nouns:
  ประวัติที่อยู่, รายละเอียดกระเป๋าเงิน.
- **Status after a colon** ("Proxy: enabled"): a short neutral form that fits any subject: เปิดใช้งานแล้ว /
  ปิดใช้งานแล้ว / ยังไม่ได้รับการยืนยัน / ถูกแช่แข็ง. Thai has no gender or number, so one word fits every label.
- **Punctuation**: Thai writes no full stop: a source ending in "." ends without a mark (as the catalog does);
  sentences inside one string are separated by a space. ":", "?", "!", "…" and "..." are kept as in the source.
- **Latin letters, never translated**: sat, sats, BTC, mBTC, msat, Electrum, Tor, LNURL, PSBT, BOLT11, xpub, SegWit,
  CPFP, RBF, HTLC, CSV, SCID, Nostr, PIN, Wi-Fi, TrustedCoin, Google Authenticator, Mempool (the catalog's
  "สระน้ำความทรงจำ" is a mistranslation and is not followed), Gossip (the term in prose; the label `Gossip` is translated,
  see Terms), Trampoline, Submarine swap, Seed, the app's
  own name.
- **Lightning**: stays in Latin letters in every entry ("เครือข่าย Lightning", "ช่องทาง Lightning"). Electrum's catalog says
  สายฟ้า in a few short labels; the fork replaces them with "Lightning" (BR-199: the `Lightning` labels of the Network
  page, Settings, wallet details and the main view; "Lightning Channel" = "ช่องทาง Lightning").
- **Channel** = "ช่องทาง" everywhere (BR-420, 05.12.2026), never the bare "ช่อง": two blind readers found that "ช่อง"
  alone reads first as a slot, gap, box or input field, then as a TV / YouTube channel; "ปิดช่อง" sounds like "plug a gap",
  "เปิดช่อง" like the idiom "open a loophole", "ไม่มีช่อง" like "no room / no chance", "ลบช่อง" like "delete a field".
  Verbs that fit a route: เปิดช่องทาง, ปิดช่องทาง, บังคับปิดช่องทาง, ส่งผ่าน / รับผ่านช่องทาง (not "ใส่ลงในช่องทาง");
  "one of your channels" = ช่องทางใดช่องทางหนึ่งของคุณ. Where "no channels" could read "no Lightning option", say the
  opened ones ("ช่องทาง Lightning ที่เปิดไว้"). Never "ช่องทางการชำระเงิน" (= "payment methods" in Thai banking) and never
  "แชนแนล". The keys where Electrum says ช่อง (or ช่องทางการชำระเงิน / ช่องทางอื่น) carry an overrides.tsv row with reason
  term-review. "ช่อง" keeps its own sense only for a field / box of a form ("ช่องนี้" = this field).
- **Counts**: Thai has one plural form; the count placeholder is always kept. Classifier after the number:
  {} บล็อก, {} การยืนยัน, ธุรกรรม {} รายการ, {} โหนด, %1 เพียร์, %1 ช่องทาง, คำ %1 คำ, ประมาณ {} นาที, {} ที่แล้ว,
  ในอีก {}.

| English | Thai | note |
|---|---|---|
| wallet | กระเป๋าเงิน | catalog |
| wallet file | ไฟล์กระเป๋าเงิน | catalog |
| wallet details | รายละเอียดกระเป๋าเงิน | |
| watching-only wallet | กระเป๋าเงินแบบดูอย่างเดียว | |
| keystore | คีย์สโตร์ | |
| cosigner | ผู้ลงนามร่วม | catalog ผู้ลงนาม |
| multisig wallet | กระเป๋าเงินแบบหลายลายเซ็น | |
| seed | Seed | catalog (สร้าง Seed ใหม่, ยืนยัน Seed) |
| seed phrase | วลี Seed | |
| seed word(s) | คำ | "save these 12 words" = จดคำ 12 คำนี้ |
| passphrase | ข้อความรหัสผ่าน | catalog |
| password | รหัสผ่าน | catalog |
| private key | คีย์ส่วนตัว | catalog has กุญแจส่วนตัว / ไพรเวตคีย์; คีย์ chosen to pair with คีย์สาธารณะ |
| public key / pubkey | คีย์สาธารณะ | catalog |
| master key | มาสเตอร์คีย์ | catalog |
| derivation path | เส้นทางที่มา (derivation path) | catalog เส้นทางที่มา |
| script type | ประเภทสคริปต์ | |
| address | ที่อยู่ | catalog |
| receive addresses | ที่อยู่สำหรับรับ | the user's own |
| change address | ที่อยู่เงินทอน | |
| change (output) | เงินทอน | catalog (dust ... เป็นเงินทอน) |
| coin(s) | เหรียญ | catalog |
| coin control | การควบคุมเหรียญ | catalog |
| transaction | ธุรกรรม | catalog |
| transaction history | ประวัติธุรกรรม | |
| local (transaction) | ในเครื่อง | status: exists only in this wallet |
| child / parent transaction | ธุรกรรมย่อย / ธุรกรรมหลัก | catalog |
| funding transaction | ธุรกรรมการโอนเงิน | catalog (swap messages) |
| claim / refund transaction | ธุรกรรมเคลมเงิน / ธุรกรรมคืนเงิน | |
| input / output | อินพุต / เอาต์พุต | catalog เอาต์พุต |
| confirmation | การยืนยัน | catalog |
| confirmed | ได้รับการยืนยันแล้ว | catalog |
| unconfirmed | ยังไม่ได้รับการยืนยัน | catalog ไม่ได้รับการยืนยัน |
| not verified (SPV) | ยังไม่ได้ตรวจสอบ | not "not confirmed" |
| block | บล็อก | catalog (the catalog's กล่อง is not followed) |
| block header | ส่วนหัวบล็อก | |
| blockchain | บล็อกเชน | catalog |
| fork / chain split | ฟอร์ก / การแยกเชน | |
| chain tips | ปลายเชน | |
| mempool | Mempool | |
| balance | ยอดคงเหลือ | catalog ยอดเงิน / จำนวนเงินคงเหลือ |
| amount | จำนวนเงิน | catalog |
| total | รวม | |
| frozen | ถูกแช่แข็ง | status; catalog แช่แข็ง |
| Freeze / Unfreeze | แช่แข็ง / ปลดแช่แข็ง | catalog (ปลดแช่แข็งเพื่อการส่ง) |
| on-chain | On-chain (label) / บนบล็อกเชน (in a sentence) | catalog บนบล็อกเชน |
| Lightning | Lightning | Latin, see rules |
| Lightning Network | เครือข่าย Lightning | catalog |
| channel | ช่องทาง | BR-420 (was ช่อง: reads "slot / gap / TV channel"); classifier %1 ช่องทาง |
| open channel | เปิดช่องทาง | BR-420 |
| close channel | ปิดช่องทาง | BR-420 |
| force-close | บังคับปิด | catalog |
| request force-close | ขอให้บังคับปิด | catalog |
| cooperative close | ปิดแบบร่วมมือ | catalog's ความร่วมมืออย่างใกล้ชิด is a mistranslation |
| delete channel | ลบช่องทาง | removes a closed channel from the list; BR-420 |
| channel backup | ข้อมูลสำรองของช่องทาง | BR-420 |
| static channel backup | ข้อมูลสำรองของช่องทางแบบคงที่ | BR-420 |
| capacity | ความจุ | catalog |
| liquidity | สภาพคล่อง | catalog |
| can send / can receive | สามารถส่ง / สามารถรับ | catalog |
| local / remote (balance, reserve) | ฝั่งเรา / ฝั่งโหนดปลายทาง | BR-420 (was ฝั่งคู่ช่อง; "ฝั่งคู่ช่องทาง" reads "a pair of channels") |
| reserve | เงินสำรอง | |
| dust / dust limit | เศษ (dust) / ขีดจำกัดเศษ | |
| node | โหนด | catalog |
| node ID | รหัสโหนด | catalog |
| node alias / node name | นามแฝงโหนด / ชื่อโหนด | catalog |
| remote node | โหนดปลายทาง | |
| peer | เพียร์ | catalog |
| route / routing | เส้นทาง / การกำหนดเส้นทาง | catalog |
| trampoline routing | การกำหนดเส้นทางแบบ Trampoline | |
| gossip | Gossip | in prose: "การกำหนดเส้นทางในเครื่อง (Gossip)"; the label `Gossip` (Network page, home chip) = "แผนที่เครือข่าย", its value line "แผนที่เครือข่าย %1%" |
| map of the Lightning Network / network map | แผนที่เครือข่าย Lightning / แผนที่เครือข่าย | |
| swap | การแลกเปลี่ยน (button: แลกเปลี่ยน) | catalog |
| submarine swap | Submarine swap | |
| swap provider | ผู้ให้บริการแลกเปลี่ยน | catalog |
| fee | ค่าธรรมเนียม | catalog |
| fee rate | อัตราค่าธรรมเนียม | catalog; never an exchange rate |
| mining fee | ค่าธรรมเนียมการขุด | catalog |
| bump fee | เพิ่มค่าธรรมเนียม | |
| historic rates | อัตราแลกเปลี่ยนย้อนหลัง | fiat exchange rates |
| invoice | ใบแจ้งหนี้ | catalog |
| offer (BOLT12) | ข้อเสนอ | BOLT12 offer (BR-631); «ข้อเสนอ Lightning», «ชำระเงินตามข้อเสนอ»; not «ใบแจ้งหนี้» |
| payment request | คำขอชำระเงิน | catalog |
| paid / unpaid | ชำระแล้ว / ยังไม่ได้ชำระ | invoice statuses |
| expired / expires / expiry | หมดอายุแล้ว / หมดอายุ / วันหมดอายุ | |
| pay | ชำระเงิน | catalog |
| send / receive | ส่ง / รับ | catalog |
| broadcast | เผยแพร่ | catalog |
| sign / signed / unsigned | ลงนาม / ลงนามแล้ว / ยังไม่ได้ลงนาม | catalog |
| sweep | กวาดเงิน | |
| label | ป้ายกำกับ | catalog |
| settings | การตั้งค่า | catalog |
| enabled / disabled | เปิดใช้งานแล้ว / ปิดใช้งานแล้ว | catalog |
| server | เซิร์ฟเวอร์ | catalog |
| history server | เซิร์ฟเวอร์ประวัติ | |
| proxy | พร็อกซี | catalog |
| relay (Nostr) | รีเลย์ | catalog |
| hardware device | อุปกรณ์ฮาร์ดแวร์ | |
| firmware | เฟิร์มแวร์ | |
| log | บันทึก (log) | |
| OK | ตกลง | |
| bitcoin (the currency, in prose) | บิตคอยน์ | "Bitcoin address" = ที่อยู่ Bitcoin (catalog) |
| QR code | คิวอาร์โค้ด | catalog |
| mnemonic (SLIP39) / share | วลีช่วยจำ / ส่วนแบ่ง | |
| two-factor authentication | การยืนยันตัวตนสองปัจจัย | |
| historical rates download / fiat | อัตราแลกเปลี่ยนย้อนหลัง / สกุลเงินเฟียต | catalog เฟียต |
| block explorer | บล็อกเอ็กซ์พลอเรอร์ | |
| Done | เสร็จสิ้น | button |
| Share | แชร์ | button |
| Max | สูงสุด | |
| technical properties | คุณสมบัติทางเทคนิค | |
| preimage | พรีอิมเมจ | Lightning payment preimage |
| just-in-time channel | ช่องทางแบบทันเวลา | BR-420 |
| sweep (private keys) | กวาดเงินจากคีย์ส่วนตัว | catalog's สับเปลี่ยน not followed |
| master public / private key | มาสเตอร์คีย์สาธารณะ / มาสเตอร์คีย์ส่วนตัว | |
| custom words (seed extension) | คำที่กำหนดเอง / ส่วนขยาย Seed | |
| biometric authentication | การยืนยันตัวตนด้วยไบโอเมตริก | |
| signing device | อุปกรณ์ลงนาม | |
| incoming / inbound liquidity | สภาพคล่องขาเข้า | |
| Manual (fee method) | กำหนดเอง | |
| Never (expiry) | ไม่มีกำหนด | |
| password strength | ความแข็งแกร่ง | |
| accounting / billing (tx output tag) | การบัญชี / การเรียกเก็บเงิน | |
| legacy / native / wrapped SegWit | แบบดั้งเดิม / SegWit แบบเนทีฟ / SegWit แบบห่อหุ้ม | script types |
| Text size / As on the phone / %1 % (Settings › Appearance) | ขนาดข้อความ / ตามโทรศัพท์ / %1% | no space before %: "125%" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | ธีมไอคอน / เส้นอำพัน / เส้นถัก / ริบบิ้น / ภาพเงาทึบ / ธีมใหม่ทุกวัน | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | แชร์ไฟล์บันทึกฉบับเต็ม | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
