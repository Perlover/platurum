# Turkish (tr_TR) glossary

Source of terms: Electrum's existing Turkish catalog (upstream `electrum.po`); where it has no term or is
inconsistent, the usual term of Turkish wallet apps (noted).

## Conventions

- **Addressing the user**: formal "siz" (plural/polite), as the catalog does: "Lütfen şifrenizi girin",
  "… istiyor musunuz?", "onaylayın". Never "sen".
- **Buttons and menu actions**: imperative verb (2nd person singular stem), as the catalog does: "Dondur",
  "Yayınla", "Kanal aç", "Kopyala", "Paylaş", "Sil", "İptal", "Tamam". A noun phrase only where the English is
  a noun ("Lightning takası").
- **Titles / labels**: noun phrase, sentence case ("Adres ayrıntıları", "Kısa kanal kimliği").
- **Confirmation questions** ("Sign message?"): passive "…-sın mı?" form: "Mesaj imzalansın mı?",
  "Lightning faturası ödensin mi?".
- **Status after a colon** ("Proxy: enabled"): neutral adjective / participle that fits any subject:
  "Aktif", "Pasif", "Dondurulmuş", "Onaylanmamış", "Ödendi", "Ödenmedi" (Turkish has no gender, so the form is
  already neutral; keep it lowercase when the source is lowercase).
- **Progress**: "…-ıyor..." with the same "..." as the source ("Kanal açılıyor...").
- **Numbers + nouns**: Turkish keeps the noun singular after a number ("5 blok", "3 onay"), so the two plural
  forms (n=1 / other) usually read the same; the count placeholder is kept in both.
- **Never translated, Latin letters**: sat, sats, BTC, mBTC, msat, Electrum, Tor, LNURL, PSBT, BOLT11, xpub,
  SegWit, CPFP, RBF, HTLC, Nostr, UTXO, SCID, ETA, PIN, the app's name. **Lightning** stays "Lightning"
  (the catalog keeps it: "Lightning Kanalı", "Lightning (dondurulmuş)"); "Lightning Network" = "Lightning Ağı".
- Hardware device names (Ledger, Trezor, BitBox02, Digital Bitbox, Jade, KeepKey, Coldcard) stay as they are.

## Terms

| English | Turkish | note |
|---|---|---|
| wallet | cüzdan | catalog |
| wallet file | cüzdan dosyası | catalog |
| watching-only wallet | yalnızca izleme cüzdanı | catalog has "sadece-izle"; this reads better |
| keystore | anahtar deposu | |
| cosigner | ortak imzalayan | catalog |
| multisig wallet | çok imzalı cüzdan | catalog "çok-imzalı" |
| seed | tohum | catalog "Tohum" |
| seed phrase | tohum ifadesi | |
| seed words | tohum kelimeleri | |
| passphrase | parola | catalog |
| password | şifre | catalog (mostly) |
| master key | ana anahtar | catalog "Ana Açık Anahtar" |
| private key | özel anahtar | catalog mixes "gizli/özel" |
| public key | açık anahtar | catalog |
| derivation path | türetme yolu | catalog |
| script type | betik türü | |
| address | adres | catalog |
| receive addresses | alma adresleri | the user's own addresses for receiving |
| change (output/address) | para üstü (çıktısı/adresi) | catalog uses "para üstü" and "değişim adresi"; "para üstü" chosen |
| coin(s) | para(lar) | catalog "Paralar" |
| transaction | işlem | catalog |
| tx (count after a number) | işlem | "3 işlem" |
| input / output | girdi / çıktı | catalog |
| confirmation | onay | catalog |
| conf. (abbrev.) | onay | |
| unconfirmed | onaylanmamış | catalog |
| local (transaction) | yerel | catalog |
| signed / unsigned / partially signed | imzalı / imzasız / kısmen imzalı | catalog "İmzalı" |
| sign | imzala (imzalamak) | catalog |
| broadcast | yayınla (yayınlamak) | catalog |
| fee | ücret (işlem ücreti) | catalog "İşlem ücreti" |
| fee rate / feerate | komisyon oranı | catalog "Komisyon oranı", "Güncel komisyon oranı"; = sat/vB, not an amount |
| mining fee | madencilik ücreti | catalog |
| relay fee | aktarma ücreti | |
| bump fee | ücreti artır | catalog "İşlem ücretini artır" |
| CPFP / child / parent transaction | CPFP / alt işlem / ana işlem | catalog's CPFP text |
| target total (CPFP) | toplam hedef | confirmation target for both txs |
| fee method: ETA / Mempool / Manual / Fixed | ETA / Bellek havuzu / Elle / Sabit | catalog "Bellek havuzu" |
| mempool | bellek havuzu | catalog |
| dust | toz | catalog "toz limiti" |
| balance | bakiye | catalog "Cüzdan bakiyesi" |
| amount | miktar | catalog |
| frozen | dondurulmuş | catalog "dondurulmuş"/"Donmuş" |
| Freeze / Unfreeze | Dondur / Dondurmayı kaldır | catalog "Dondur" |
| on-chain | zincir üstü | no catalog term; usual Turkish |
| unmatured | olgunlaşmamış | mined coins not yet spendable |
| capacity | kapasite | catalog "Sığa" (physics term) not used |
| liquidity | likidite | |
| can send / can receive | gönderilebilir / alınabilir | labels next to an amount |
| you can send / you can receive | gönderebileceğiniz / alabileceğiniz | |
| invoice | fatura | catalog |
| offer (BOLT12) | teklif | BOLT12 offer (BR-631); «Lightning teklifi», «Teklif ödemesi»; not «fatura» |
| payment request / request | ödeme talebi / talep | catalog "Ödeme Talebi" |
| paid / unpaid | ödendi / ödenmedi | invoice status |
| expired / expiry | süresi doldu / geçerlilik süresi | catalog "Süresi dolmuş" |
| payment | ödeme | catalog |
| pay | öde | |
| send / receive | gönder / al | catalog |
| channel | kanal | catalog |
| channel backup | kanal yedeği | catalog "Kanal Yedekleme" |
| open channel | kanal aç | catalog |
| close channel | kanalı kapat | catalog |
| cooperative close | karşılıklı kapatma | |
| force-close | zorla kapatma (zorla kapatmak) | |
| delete channel | kanalı sil | removes a closed channel from the list |
| funding transaction | fonlama işlemi | |
| funding outpoint | fonlama çıkış noktası | |
| closing transaction | kapanış işlemi | |
| commitment transaction | taahhüt işlemi | |
| short channel ID / SCID alias | kısa kanal kimliği / SCID takma adı | catalog "Kanal Kimliği" |
| initiator | başlatan | |
| node | düğüm | catalog "düğüm" ("%d düğüme bağlanıldı"); a few catalog labels say "Node" |
| Save (button) | Kaydet | BR-478: the verb, not Electrum's noun «Kayıt» |
| Lightning Node ID (label) | Lightning düğüm kimliği | BR-478: not Electrum's «Lightning Node ID'si» |
| node ID | düğüm kimliği | |
| remote node / remote peer | uzak düğüm / uzak eş | |
| peer | eş | as Bitcoin Core Turkish "Eşler" |
| counterparty | karşı taraf | |
| Lightning Network map / graph | Lightning Ağı haritası / ağ grafiği | |
| gossip | gossip | protocol name, kept; "local routing (gossip)" = "yerel yönlendirme (gossip)" |
| trampoline (routing / node) | trampoline (yönlendirme / düğümü) | protocol name, kept |
| route / routing | rota / yönlendirme | |
| swap | takas | catalog |
| submarine swap | denizaltı takası | |
| Submarine Payments | Denizaltı Ödemeleri | feature name |
| swap provider | takas sağlayıcısı | |
| claim transaction | tahsil işlemi | swap second stage |
| refund transaction | iade işlemi | |
| preimage | ön görüntü | |
| sweep | süpür (süpürmek) | catalog "&Süpür" |
| server | sunucu | catalog |
| history server | geçmiş sunucusu | |
| proxy | vekil sunucu | catalog |
| auto-connect | otomatik bağlan | |
| block / block header | blok / blok başlığı | catalog |
| blockchain | blok zinciri | catalog |
| fork | çatallanma | |
| Nostr relay | Nostr rölesi | |
| plugin | eklenti | catalog |
| hardware device | donanım cihazı | catalog |
| firmware | donanım yazılımı | |
| label | etiket | catalog |
| settings / preferences | ayarlar | catalog |
| enabled / disabled (status) | aktif / pasif | catalog |
| enable / disable (action) | etkinleştir / devre dışı bırak | catalog |
| fiat | itibari para | catalog "Resmi Para"/"Fiat" |
| historical rates | geçmiş kurlar | fiat exchange rates |
| capital gains | sermaye kazançları | |
| share (SLIP-39) | pay | |
| mnemonic | anımsatıcı | SLIP-39 errors |
| checksum | sağlama toplamı | |
| log | günlük | |
| crash report | çökme raporu | |
| OK / Ok | Tamam | catalog |
| Cancel | İptal | catalog |
| min / max | min / maks | |
| funds | fonlar | "All on-chain funds" = "Tüm zincir üstü fonlar" |
| payment hash | ödeme hash'i | |
| routing hints | yönlendirme ipuçları | invoice field |
| fallback address | yedek adres | invoice field |
| chain tips | zincir uçları | network page (forks) |
| incoming / inbound liquidity | gelen likidite | |
| withdraw / withdrawal (LNURL) | çek / çekim | "LNURL çekim talebi" |
| Max Forward / Max Reverse (swap provider) | Maks. ileri takas / Maks. ters takas | forward = on-chain→Lightning, reverse = Lightning→on-chain |
| just-in-time channel | anında açılan kanal | |
| connect string | bağlantı dizesi | |
| Pubkey | açık anahtar | |
| seed extension / custom words | tohum uzantısı / özel kelimeler | |
| master public / private key | ana açık / özel anahtar | |
| authenticator (app / code / secret) | doğrulayıcı (uygulaması / kodu / gizli anahtarı) | "Google Authenticator" kept as a name |
| OTP secret | OTP gizli anahtarı | |
| biometric authentication | biyometrik kimlik doğrulama | |
| theme: System / Light / Dark | Sistem / Açık / Koyu | |
| unmetered network | kotasız ağ | |
| debug log / log file | hata ayıklama günlüğü / günlük dosyası | |
| tx in/out suffixes: mine / accounting / reserve / billing / swap | sizin / muhasebe / rezerv / faturalandırma / takas | lowercase suffix after an address |
| Billing (2FA) | Faturalandırma | |
| watch-only | yalnızca izleme | |
| HW (wallet tag) | Donanım | hardware wallet |
| Mined at (short id) | Kazıldığı blok | |
| script types: legacy / wrapped segwit / native segwit | eski / sarmalanmış segwit / yerel segwit | |
| password strength: Medium / Strong / Very Strong | Orta / Güçlü / Çok güçlü | label "Strength" = "Güç" |
| Done | Bitti | button closing a paid invoice |
| Text size / As on the phone / %1 % (Settings › Appearance) | Metin boyutu / Telefondaki gibi / %%1 | % before the number, no space: "%125" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Simge teması / Kehribar iplik / Örgü çizgi / Şerit / Dolu siluet / Her gün yeni bir tema | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Tam günlük dosyasını paylaş | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
