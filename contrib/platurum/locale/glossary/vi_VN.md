# Vietnamese (vi_VN) glossary

Source of the terms: Electrum's existing Vietnamese catalog (`electrum.po`, vi_VN — small, ~190 strings); where it has
none, or where it is plainly wrong (marked "catalog wrong"), the usual term of Vietnamese wallet apps.

## Conventions

- **Address**: "bạn" (lower case inside a sentence), as the catalog does ("ví của bạn", "Vui lòng điền mật khẩu").
  Polite requests: "Vui lòng …". No "quý khách", no "anh/chị".
- **Buttons and menu items**: imperative verb phrase, sentence case, no final period ("Sao chép", "Lưu", "Huỷ bỏ",
  "Xoá", "Đóng", "Mở kênh", "Tăng phí"). Short confirm button "OK" (the catalog's "Đồng ý." has a stray period).
- **Setting titles** (switches): verb phrase or noun phrase, no final period ("Dùng định tuyến trampoline").
- **Progress texts**: "Đang …" + "..." ("Đang đồng bộ...", "Đang phát sóng giao dịch...").
- **Status after a colon** ("Proxy: enabled"): lower-case short form that fits any subject: "đã bật", "đã tắt",
  "đã kết nối", "đã đóng băng". As a standalone label/status: capitalised ("Đã bật").
- **Questions**: "Bạn có chắc muốn … không?" / "Bạn có muốn … không?"; action questions short: "Đóng kênh Lightning?".
- **Spelling**: the catalog writes the old tone placement — "Xoá", "Huỷ", "khoá", "mã hoá", "hoá đơn", and "kí"/"chữ kí".
  New strings follow it so screens agree: oá/oè/uỷ, "kí".
- **Never translated** (Latin letters as is): sat, sats, BTC, mBTC, msat, Bitcoin, Electrum, Tor, LNURL, PSBT, BOLT11,
  xpub, SegWit, CPFP, RBF, Nostr, HTLC, UTXO, ETA, Mempool (fee method name), the app's name.
- **Lightning**: kept as "Lightning" ("kênh Lightning", "mạng Lightning", "hoá đơn Lightning"); the catalog never
  translates it.
- **Plural**: one form (nplurals=1); the noun does not change after a number ("3 khối", "5 kênh").
- Abbreviation "GD" (giao dịch) only where the catalog has it or space is very short ("Tăng phí GD").

## Terms

| English | Vietnamese | note |
|---|---|---|
| wallet | ví | catalog |
| wallet file | tệp ví | catalog |
| watching-only wallet | ví chỉ xem | |
| channel | kênh | |
| Lightning channel | kênh Lightning | |
| channel backup | bản sao lưu kênh | |
| static channel backup | bản sao lưu kênh tĩnh | |
| open channel (button) | Mở kênh | |
| close channel (button) | Đóng kênh | catalog "Close" → "Đóng" |
| Channel closing (history label) | Đóng kênh | noun use |
| force-close | buộc đóng | "Buộc đóng kênh"; noun "việc buộc đóng" |
| cooperative close | đóng hợp tác | |
| delete channel | Xoá kênh | removes a closed channel from the list |
| fee | phí | catalog |
| mining fee | phí đào | |
| transaction fee | phí giao dịch | |
| fee rate / feerate | mức phí | sat/vB rate, never an amount, never an exchange rate |
| fixed rate (fee picker) | mức phí cố định | |
| relay fee | phí chuyển tiếp | |
| bump fee | Tăng phí | catalog "Tăng phí GD" (that exact string stays) |
| child pays for parent | GD con trả cho GD mẹ (CPFP) | catalog |
| historic rates | tỷ giá lịch sử | fiat exchange rates |
| exchange rate | tỷ giá | |
| Manual (fee method) | Thủ công | set by hand |
| invoice | hoá đơn | |
| offer (BOLT12) | offer | BOLT12 offer (BR-631): kept in Latin letters like «on-chain», «gossip», «preimage» — «đề nghị» reads as a request next to «yêu cầu thanh toán», «báo giá» is a price quote; «offer Lightning», «Thanh toán offer» |
| payment request | yêu cầu thanh toán | catalog |
| Paid / Unpaid | Đã thanh toán / Chưa thanh toán | invoice statuses |
| Expired | Đã hết hạn | catalog |
| Expiry | Thời hạn | label |
| seed | hạt giống | catalog |
| seed words | các từ hạt giống | |
| passphrase (seed extension) | cụm mật khẩu | catalog uses "mật khẩu" for both; kept distinct from password |
| password | mật khẩu | catalog |
| private key | khoá riêng | catalog |
| public key | khoá công khai | |
| master public key | khoá công khai chủ | catalog "Khoá công chủ" |
| master private key | khoá riêng chủ | catalog |
| master key | khoá chủ | |
| keystore | kho khoá | |
| cosigner | người đồng kí | |
| multisig wallet | ví đa chữ kí | |
| hardware wallet / device | ví cứng / thiết bị phần cứng | |
| node | nút | |
| node ID | ID nút | |
| remote node | nút từ xa | |
| peer | nút ngang hàng | |
| channel counterparty | đối tác kênh | |
| swap | hoán đổi | |
| swap provider | nhà cung cấp hoán đổi | |
| submarine swap | hoán đổi submarine | technical name kept in Latin after the noun |
| reverse submarine swap | hoán đổi submarine ngược | |
| Submarine Payments | Thanh toán Submarine | feature name |
| address | địa chỉ | catalog |
| receive addresses | địa chỉ nhận | the user's own receiving addresses |
| change address | địa chỉ tiền thối | |
| transaction | giao dịch | catalog |
| funding transaction | giao dịch cấp vốn | |
| claim / claiming transaction | giao dịch nhận về | |
| commitment transaction | giao dịch cam kết | |
| child / parent transaction | giao dịch con / mẹ | catalog |
| input / output | đầu vào / đầu ra | |
| confirmation | xác nhận | catalog |
| unconfirmed | chưa xác nhận | |
| local (tx status) | cục bộ | |
| coin (UTXO) | đồng coin | |
| frozen | đã đóng băng | coins/channel frozen by the user |
| Freeze / Unfreeze | Đóng băng / Bỏ đóng băng | buttons |
| balance | số dư | catalog wrong ("Tình trạng" = status) |
| amount | số tiền | catalog (lower-case there; capitalise as a label) |
| on-chain | on-chain | Vietnamese wallets keep it; "trên chuỗi" avoided |
| blockchain | chuỗi khối | catalog |
| block | khối | |
| block header | tiêu đề khối | |
| capacity | dung lượng | |
| liquidity | thanh khoản | |
| can send / can receive | Có thể gửi / Có thể nhận | |
| Send / Receive / Pay | Gửi / Nhận / Thanh toán | catalog |
| server | máy chủ | catalog |
| proxy | proxy | |
| gossip | gossip | protocol name, kept |
| trampoline routing | định tuyến trampoline | |
| network | mạng | catalog |
| map of the Lightning Network | bản đồ mạng Lightning | |
| label | nhãn | catalog |
| settings / preferences | Cài đặt | catalog "Thiết đặt Electrum" (that string stays) |
| enabled / disabled (status) | đã bật / đã tắt | |
| Enable / Disable (button) | Bật / Tắt | |
| broadcast | phát sóng | catalog ("Đang phát sóng giao dịch...") |
| sign / signature | kí / chữ kí | catalog |
| verify | xác minh | catalog |
| sweep | quét | catalog |
| Copy / Paste / Share / Scan | Sao chép / Dán / Chia sẻ / Quét | catalog "Sao chép" |
| Save / Edit / Delete | Lưu / Sửa / Xoá | catalog |
| Connect / Connected / Disconnected | Kết nối / Đã kết nối / Đã ngắt kết nối | catalog |
| Auto-connect | Tự động kết nối | |
| online / offline | trực tuyến / ngoại tuyến | catalog "Ngoại tuyến" |
| Error / Warning | Lỗi / Cảnh báo | catalog |
| Cancel / Back / Next | Huỷ bỏ / Trở lại / Tiếp | catalog |
| file | tệp | catalog mixes "tệp"/"tập tin"; use "tệp" |
| plugin | phần bổ trợ | catalog |
| log | nhật kí | |
| crash report | báo cáo sự cố | |
| capital gains | lãi vốn | |
| derivation path | đường dẫn dẫn xuất | |
| script type | loại script | |
| fork | phân nhánh | |
| preimage | preimage | technical term, kept |
| payment hash | mã băm thanh toán | |
| clipboard | bộ nhớ tạm | catalog |
| base unit | đơn vị tính | catalog |
| fiat | tiền pháp định | |
| change (tx change) | tiền thối | "Gửi tiền thối sang Lightning" |
| refund transaction | giao dịch hoàn tiền | |
| route / path (Lightning) | đường đi | "Không tìm thấy đường đi" |
| network graph | đồ thị mạng | |
| dust / dust limit | bụi / ngưỡng bụi | |
| anchor output | đầu ra neo (anchor) | |
| relay (Nostr) | relay | "Relay Nostr" |
| firmware | firmware | |
| mnemonic | cụm từ ghi nhớ | SLIP39 errors |
| share (SLIP39) | phần chia sẻ | |
| Preserve / Decrease payment (bump fee) | Giữ nguyên / Giảm khoản thanh toán | |
| locktime | locktime | technical term, kept |
| mempool | mempool | |
| pair (hardware device) | ghép nối | |
| two-factor authentication | xác thực hai yếu tố | |
| forwarding (history label) | Chuyển tiếp | |
| Signed / Unsigned / Partially signed | Đã kí / Chưa kí / Đã kí một phần | |
| Not verified (SPV) | Chưa xác minh | not "chưa xác nhận" |
| Technical properties | Thông số kĩ thuật | i-spelling as "kí" |
| Unmatured (coinbase) | Chưa trưởng thành | |
| short channel ID / SCID alias | ID kênh rút gọn / bí danh SCID | |
| funding outpoint | outpoint cấp vốn | |
| Initiator (channel) | Bên khởi tạo | |
| target (fee picker) | Mục tiêu | "Target total" (CPFP) → "Mục tiêu chung" |
| Max Forward / Max Reverse (swap) | Tối đa thuận / Tối đa ngược | forward = normal submarine swap |
| receiving / sending capacity | dung lượng nhận / dung lượng gửi | |
| incoming / inbound liquidity | thanh khoản nhận vào | |
| just-in-time channel | kênh just-in-time | kept |
| signing device / signing wallet | thiết bị kí / ví kí | |
| message (sign/verify) | thông điệp | |
| biometric authentication | xác thực sinh trắc học | |
| seed extension / custom words | phần mở rộng hạt giống / từ tuỳ chỉnh | |
| Wallets (list page title) | Danh sách ví | "Ví" is the single wallet |
| HW (wallet tag) | Ví cứng | |
| Billing (TrustedCoin) | Tính phí | output tag "billing" → "tính phí" |
| mine / accounting / reserve (tx I/O tags) | của tôi / kế toán / dự trữ | |
| legacy / wrapped segwit / native segwit | kiểu cũ / segwit bọc / segwit gốc | script types |
| OTP secret / Authenticator secret | khoá bí mật OTP / khoá bí mật Authenticator | |
| Options / More options | Tuỳ chọn / Thêm tuỳ chọn | |
| Done / Finish / Next | Xong / Hoàn tất / Tiếp | |
| Text size / As on the phone / %1 % (Settings › Appearance) | Cỡ chữ / Theo điện thoại / %1% | no space before %: "125%" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Chủ đề biểu tượng / Sợi hổ phách / Đường đan / Dải ruy băng / Hình bóng đặc / Mỗi ngày một chủ đề mới | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Chia sẻ tệp nhật kí đầy đủ | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
| Amount / Message (field labels) | Số tiền / Tin nhắn | BR-478: capitalised, no final period (Electrum: «số tiền», «Tin nhắn.») |
