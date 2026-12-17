# Indonesian (id_ID) glossary

Source of the terms: Electrum's existing Indonesian catalog (`electrum.po`, id_ID); where it has none, or where it
is plainly wrong (marked "catalog wrong"), the usual term of Indonesian wallet apps.

## Conventions

- **Address**: formal "Anda" (capital A), as the catalog does almost everywhere. Never "kamu" / "anda".
  Polite requests: "Harap …" / "Silakan …".
- **Buttons and menu items**: imperative base verb, sentence case ("Buka saluran", "Salin", "Hapus", "Kirim",
  "Terapkan", "Bekukan", "Naikkan biaya"). Short confirmation button: "Oke" (catalog).
- **Setting titles** (switches): imperative phrase, no final period ("Gunakan perutean trampoline").
- **Progress texts**: me- verb + "..." ("Membuka saluran...", "Menyiarkan transaksi...", "Mengumpulkan log...").
- **Status after a colon** ("Proxy: enabled"): lower-case predicative form that fits any subject: "aktif",
  "nonaktif", "terhubung", "dibekukan". No article.
- **Questions**: "Apakah Anda yakin …?" / short "Yakin ingin menghapus …?"; action questions as an imperative with "?"
  ("Tanda tangani pesan?", "Bayar tagihan Lightning?").
- **Never translated** (Latin letters as is): sat, sats, BTC, mBTC, msat, Bitcoin, Electrum, Tor, LNURL, PSBT,
  BOLT11, xpub, SegWit, CPFP, RBF, Nostr, HTLC, TrustedCoin, Mempool, the app's name.
- **Lightning**: kept as "Lightning" ("saluran Lightning", "Jaringan Lightning", "tagihan Lightning"), as in the
  catalog's only sentence with it ("Buka saluran Lightning?"). NOTE: the catalog translates the bare label
  "Lightning" as "Kilat" (BalanceSummary, BalanceDetails, NetworkOverview, Preferences, …); those old strings stay,
  so a screen may show "Kilat" next to new "Lightning …" strings — coordinator decision pending.
- Plural: Indonesian has one form (nplurals=1); the noun does not change after a number ("3 blok", "5 saluran").
- Time spans ("about {} days") are used inside "{} yang lalu" / "dalam {}": "sekitar {} hari".
- n/a = "t/a".

## Terms

| English | Indonesian | note |
|---|---|---|
| wallet | dompet | catalog |
| wallet details | Detail dompet | |
| watching-only wallet | dompet hanya-lihat | catalog |
| channel | saluran | catalog (occasionally "kanal"; use "saluran") |
| Lightning channel | saluran Lightning | |
| channel backup | cadangan saluran | catalog |
| static backup | cadangan statis | catalog |
| open channel (button) | Buka saluran | catalog "Buka Saluran" |
| Open channel (history label) | Pembukaan saluran | noun, history label |
| close channel | Tutup saluran | catalog |
| force-close | tutup paksa / penutupan paksa | catalog |
| cooperative close | penutupan kooperatif | |
| delete channel | Hapus saluran | removes a closed channel from the list |
| fee | biaya | catalog label "Biaya transaksi"; in compounds "biaya" |
| mining fee | biaya penambangan | catalog wrong ("Bebas menambang koin") |
| fee rate / feerate | tingkat biaya | catalog ("Feerate" → "Tingkat Biaya"); the sat/vB rate, never an amount |
| fixed rate (fee picker) | tingkat biaya tetap | fee rate, not exchange rate |
| relay fee | biaya relay | |
| bump fee | Naikkan biaya | catalog "Naikkan biaya transaksi" |
| historic rates | kurs historis | fiat exchange rates |
| exchange rate | kurs / nilai tukar | |
| Manual (fee method) | Manual | set by hand |
| ETA (fee method) | ETA | catalog "EWT" is a mistranslation; keep ETA |
| invoice | tagihan | catalog ("Invoices" → "Tagihan") |
| offer (BOLT12) | penawaran | BOLT12 offer (BR-631); «penawaran Lightning», «Pembayaran penawaran»; not «tagihan» |
| payment request | permintaan pembayaran | catalog |
| Paid | Lunas | catalog; invoice status |
| Unpaid | Belum dibayar | invoice status |
| Expired | Kedaluwarsa | status |
| Expiry | Kedaluwarsa | label (catalog "Kadaluwarsa"); spell "kedaluwarsa" (KBBI) |
| seed | benih | catalog (QML wizard uses "benih") |
| seed phrase | frasa benih | |
| passphrase | frasa sandi | catalog "Passphrase:" → "Frasa sandi:" |
| password | kata sandi | catalog |
| private key | kunci privat | catalog |
| public key | kunci publik | catalog |
| master public key | kunci publik utama | catalog |
| master key | kunci master | |
| keystore | keystore | catalog |
| cosigner | cosigner | catalog |
| multisig wallet | dompet multisig | |
| hardware device | perangkat keras | |
| node | node | catalog ("Node yang terhubung") |
| node ID | ID node | |
| remote node | node jarak jauh | catalog |
| peer | rekan | catalog ("Terhubung ke {} rekan", "rekan jarak jauh") |
| channel counterparty | mitra saluran | |
| swap | swap | catalog ("penyedia swap") |
| Swap (button) | Tukar | the button on the Channels tab that opens the swap (BR-478); the noun in sentences stays "swap" |
| swap provider | penyedia swap | catalog |
| submarine swap | submarine swap | |
| Submarine Payments | Pembayaran Submarine | feature name |
| address | alamat | catalog |
| receive addresses | alamat penerimaan | the user's own receiving addresses |
| change address | alamat kembalian | catalog |
| change (tx change) | kembalian | catalog |
| transaction | transaksi | catalog |
| funding transaction | transaksi pendanaan | |
| claim transaction | transaksi klaim | |
| refund transaction | transaksi pengembalian dana | |
| child / parent transaction | transaksi anak / induk | catalog |
| input / output | input / output | catalog mixes "masukan/keluaran"; input/output in technical sentences |
| confirmation | konfirmasi | catalog |
| unconfirmed | belum dikonfirmasi | catalog |
| local (tx status) | lokal | |
| frozen | dibekukan | catalog ("Alamat dibekukan"); coins/channel frozen by the user |
| Freeze | Bekukan | button |
| Unfreeze | Batal bekukan | button (pattern "Batal arsipkan"); "Cairkan" avoided (= cash out) |
| balance | saldo | catalog |
| local balance | saldo lokal | |
| on-chain | on-chain | catalog has "di rantai"; keep "on-chain" |
| capacity | kapasitas | catalog |
| liquidity | likuiditas | |
| can send / can receive | Dapat mengirim / Dapat menerima | catalog |
| amount | jumlah | catalog |
| total | total | |
| server | server | catalog |
| proxy | proxy | catalog |
| gossip | gossip | in prose: "perutean lokal (gossip)"; the label `Gossip` (Network page, home chip) = "Peta jaringan", its value line "peta jaringan %1%" |
| trampoline routing | perutean trampoline | catalog "routing trampoline"; "perutean" for new strings |
| route / path | rute / jalur | |
| map of the Lightning Network / network map | peta Jaringan Lightning / peta jaringan | |
| network graph | graf jaringan | |
| label | label | catalog |
| settings / preferences | Pengaturan | catalog |
| enabled / disabled (status) | aktif / nonaktif | catalog "Aktif"/"Dinonaktifkan" |
| Enable / Disable (button) | Aktifkan / Nonaktifkan | catalog |
| broadcast (verb) | siarkan / menyiarkan | catalog "Menyiarkan transaksi..."; NOT "Kirim" (= Send) |
| sign | Tanda tangani / menandatangani | catalog |
| sweep | sapu / menyapu | catalog |
| Send / Receive / Pay | Kirim / Terima / Bayar | catalog |
| Copy / Paste / Share / Scan | Salin / Tempel / Bagikan / Pindai | catalog (Salin, Tempel, pemindai) |
| Save / Edit / Delete | Simpan / Ubah / Hapus | |
| Connect (button) | Hubungkan | |
| Connecting | Menghubungkan | |
| Connected / Disconnected / Connecting (status label: Home chip, Settings, server list) | Terhubung / Terputus / Menghubungkan | BR-478: a status label standing alone starts with a capital, as its neighbours; after a colon it is lower case (rule above) |
| Auto-connect | Sambung otomatis | |
| Error / Warning | Kesalahan / Peringatan | catalog |
| Cancel / Back / Next | Batal / Kembali / Berikutnya | catalog |
| Default (language) | Bawaan | |
| More options | Opsi lainnya | |
| derivation path | jalur derivasi | |
| script type | jenis skrip | catalog "Jenis script"; "skrip" in new strings |
| block | blok | catalog |
| fork / chain | fork / chain | |
| online / offline | online / offline | |
| log | log | |
| file | file | catalog mixes "berkas"/"file"; use "file" |
| plugin | plugin | catalog |
| fiat | fiat | catalog wrong (long paraphrase) |
| capital gains | keuntungan modal | catalog |
| dust | dust | catalog |
| share (SLIP39) | share | |
| pubkey | kunci publik | label "Pubkey", "node uri/pubkey" |
| payment hash | hash pembayaran | |
| preimage | preimage | technical term, kept |
| routing hints | petunjuk perutean | invoice property |
| fallback address | alamat cadangan | on-chain address in a Lightning invoice |
| incoming / inbound liquidity | likuiditas masuk | |
| Max Forward / Max Reverse (swap) | Maks. swap maju / Maks. swap balik | forward = on-chain→Lightning, reverse = Lightning→on-chain |
| just-in-time channel | saluran just-in-time | LSP term, kept |
| relay (Nostr) | relay | "Relay Nostr" |
| withdraw (LNURL) | tarik / penarikan | button "Tarik..." |
| sweep transaction | transaksi sapu | |
| signing device | perangkat penandatangan | |
| watch only (tag) | Hanya-lihat | |
| HW (wallet tag) | Perangkat keras | |
| seed extension / custom words | ekstensi benih / kata khusus | |
| derivation prefix | prefiks derivasi | |
| fingerprint (BIP32) | sidik jari | |
| reserve (tx output tag) | dana cadangan | anchor reserve, not a backup |
| mine (tx in/out tag) | milik Anda | |
| billing | penagihan | TrustedCoin |
| authentication / biometric | autentikasi / autentikasi biometrik | |
| clipboard | papan klip | |
| Copied! | Disalin! | |
| Ok (button) | Oke | |
| script type names (legacy, native segwit, wrapped segwit) | kept in Latin as is | technical names with p2… in brackets |
| Text size / As on the phone / %1 % (Settings › Appearance) | Ukuran teks / Seperti di ponsel / %1% | no space before %: "125%" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Tema ikon / Untai ambar / Garis anyaman / Pita / Siluet padat / Tema baru setiap hari | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Bagikan file log lengkap | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
