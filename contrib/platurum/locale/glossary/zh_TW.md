# Glossary: Chinese (Traditional, Taiwan), zh_TW

Rules of this language (follow STYLE.md first):

- **Addressing the user**: polite 「您」 everywhere, as Electrum's existing zh_TW catalog does (您 64 times, 你 9); 「你」 is
  not used in new strings.
- **Buttons**: a short imperative verb or verb phrase, no 「請」: 發送, 接收, 開啟通道, 凍結, 解除凍結, 掃描, 連線, 完成.
  Titles and labels are nouns: 位址詳細資料, 位址歷史, 色彩主題. Questions in confirmation dialogs: 「要……嗎？」
  (要關閉 Lightning 通道嗎？).
- **Status after a colon** ("Proxy: enabled"): the neutral short status 已啟用 / 已停用 / 已凍結 / 未確認 (Chinese has no
  gender or number; the same word fits every subject). Full-width colon 「：」 inside Chinese text.
- **Punctuation**: full-width 。，：？！（）、 and 「」 quotes; "/" between two Chinese words = 「／」. "..." and "…" are kept
  as in the source, as the existing catalog does (請稍候...).
- **Spacing**: one half-width space between Chinese and Latin words, numbers or placeholders (使用 {} 時, 3 個區塊,
  Lightning 通道); none next to full-width punctuation.
- **Latin letters, never translated**: sat, sats, BTC, mBTC, msat, Electrum, Tor, LNURL, PSBT, BOLT11, xpub, SegWit,
  CPFP, RBF, HTLC, UTXO, Nostr, PIN, OTP, Wi-Fi, TrustedCoin, Google Authenticator, the app's own name (Platurum).
- **Lightning**: stays in Latin letters (the existing zh_TW catalog never translates it): Lightning 通道, Lightning 付款,
  Lightning 發票, Lightning 網路, Lightning 網路地圖.
- **Seed** = 「助記詞」 everywhere (BR-415, 04.12.2026): Electrum's 「種苗」 reads as «seedlings, nursery stock» to a Taiwanese
  reader (a second reader confirmed it), and 種子 is rare in wallets; 助記詞 is the word wallets and scam warnings in Taiwan use.
  The keys where Electrum says 種苗 / 種子 carry an overrides.tsv row with reason term-review. Never 種苗 or 種子 again.
- Measure words with counts: 個區塊, 個確認, 筆交易, 個通道, 個節點, 個單字, 個字元, 個分片.

| English | Chinese (Traditional) | note |
|---|---|---|
| wallet | 錢包 | Electrum catalog |
| wallet file | 錢包檔案 | |
| watching-only wallet | 僅限觀看錢包 | Electrum catalog |
| keystore | 密鑰庫 | Electrum catalog |
| cosigner | 共同簽署者 | Electrum catalog |
| multisig / multi-signature | 多重簽章 | Electrum catalog |
| seed | 助記詞 | BR-415; label "Seed" = 助記詞; 從助記詞還原, 相同的助記詞, 建立新的助記詞 |
| seed phrase / seed words / recovery words | 助記詞 | no 單字 after it: 12 個助記詞 |
| one seed word | 助記詞單字 | "save these 12 words" = 這 12 個單字 |
| mnemonic (SLIP39 messages) | 助記詞 | the same word as seed (a SLIP39 share is a set of recovery words too) |
| share (SLIP39 Shamir share) | 分片 | not 分享 (= to share) |
| passphrase | 密語 | Electrum catalog |
| password | 密碼 | |
| private key / public key | 私鑰 / 公鑰 | Electrum catalog |
| master key | 主金鑰 | catalog's 主鍵 is a database term |
| PIN | PIN 碼 | Electrum catalog (禁用PIN碼) |
| derivation path | 衍生路徑 | |
| script type | 腳本類型 | |
| address | 位址 | Electrum catalog |
| receive addresses / change addresses | 接收位址 / 找零位址 | the user's own addresses |
| change (output) | 找零 | |
| transaction | 交易 | counted with 筆: 3 筆交易 |
| parent / child transaction | 父交易 / 子交易 | |
| funding transaction | 注資交易 | |
| claim transaction / refund transaction | 領取交易 / 退款交易 | |
| commitment transaction | 承諾交易 | |
| confirmation | 確認 | {} 個確認 (existing app string); "conf." = 個確認 |
| confirmed / unconfirmed | 已確認 / 未確認 | |
| local (transaction) | 本地 | |
| not verified | 未驗證 | SPV, not 未確認 |
| unmatured | 未成熟 | |
| block / block header | 區塊 / 區塊頭 | {} 個區塊 |
| fork / chain split | 分叉 / 鏈分裂 | |
| mempool | 記憶池 | |
| coins | 錢幣 | Electrum catalog |
| balance | 存額 | Electrum catalog; "Insufficient balance/funds" = 餘額不足 (catalog) |
| funds | 資金 | |
| amount | 金額 | Electrum catalog |
| fee | 手續費 | Electrum catalog |
| fee rate / feerate | 手續費率 | never 匯率 |
| mining fee | 礦工費 | |
| relay fee | 中繼手續費 | |
| fee estimates | 手續費估算 | |
| ETA / Mempool / FIXED (fee methods) | 預估時間 / 記憶池 / 固定 | |
| Bump fee | 補進費 | Electrum catalog (button); in sentences 提高手續費 |
| dust | 粉塵 | |
| satoshis (word in a sentence) | 聰 | the unit sat stays Latin |
| on-chain | 鏈上 | "[Onchain]" = [鏈上] |
| frozen | 已凍結 | status; Electrum catalog 凍結 |
| Freeze / Unfreeze | 凍結 / 解除凍結 | buttons |
| send / receive / pay | 發送 / 接收 / 支付 | never swap |
| payment | 付款 | |
| Paid / Unpaid | 已支付 / 未支付 | Electrum catalog 已支付 |
| invoice | 發票 | Electrum catalog |
| offer (BOLT12) | 報價 | BOLT12 offer (BR-631); «Lightning 報價», «支付報價»; not 發票 |
| payment request / request | 支付請求 / 請求 | Electrum catalog |
| Expiry / Expired | 到期時間 / 已過期 | |
| recipient / payee | 收款方 | |
| sign | 簽署 | Electrum catalog |
| signature | 簽章 | |
| signed / unsigned / partially signed | 已簽署 / 未簽署 / 部分簽署 | |
| broadcast | 廣播 | Electrum catalog |
| sweep | 清掃 | Electrum catalog |
| label | 標籤 | Electrum catalog |
| fiat | 法幣 | Electrum catalog |
| historic rates | 歷史匯率 | fiat exchange rates |
| base unit | 基本單位 | Electrum catalog |
| channel | 通道 | existing app strings (%1 個通道) |
| channel backup | 通道備份 | catalog also has 支付通道備份 |
| static channel backup | 靜態通道備份 | |
| open / close a channel | 開啟通道 / 關閉通道 | history labels: 通道開啟 / 通道關閉 |
| force-close | 強制關閉 | |
| CSV delay | CSV 延遲 | |
| capacity | 容量 | |
| liquidity | 流動性 | |
| can send / can receive | 可發送 / 可接收 | |
| node / node id | 節點 / 節點 ID | existing app string 選擇建議的節點 |
| peer | 對等節點 | "remote peer" = 遠端節點 |
| remote node / counterparty | 遠端節點 / 通道對手方 | |
| trampoline / trampoline routing / trampoline node | 彈跳床 / 彈跳床路由 / 彈跳床節點 | |
| gossip | Gossip 協定 | in prose: "本地路由（Gossip 協定）"; the label `Gossip` (Network page, home chip) = "網路地圖", its value line "網路地圖 %1%" |
| local routing | 本地路由 | |
| route / path | 路由 / 路徑 | |
| network graph | 網路圖 | |
| map of the Lightning Network / network map | Lightning 網路地圖 / 網路地圖 | |
| swap / submarine swap | 交換 / 潛艇交換 | |
| Submarine Payments | 潛艇付款 | |
| swap provider / swap server | 交換服務商 / 交換伺服器 | |
| preimage | 原像 | |
| Nostr relay | Nostr 中繼站 | |
| server / history server | 伺服器 / 歷史伺服器 | Electrum catalog 伺服器 |
| lagging (server) | 滯後 | |
| proxy | 代理 | Electrum catalog |
| auto-connect | 自動連線 | |
| Connect / Connected / Connecting | 連線 / 已連線 / 正在連線 | |
| offline / online | 離線 / 上線 | |
| settings / preferences | 設定 / 偏好設定 | Electrum catalog |
| Settings (tab, page title) | 設定 | BR-478: not Electrum's «設定值» (setting values) |
| enabled / disabled | 已啟用 / 已停用 | status (catalog: 密碼已停用) |
| Enable / Disable | 啟用 / 停用 | buttons |
| Show / Hide | 顯示 / 隱藏 | |
| QR code | QR 碼 | |
| Scan | 掃描 | |
| OK / Cancel / Done | 確定 / 取消 / 完成 | Electrum catalog |
| Edit / Delete / Copy / Paste / Save | 編輯 / 刪除 / 複製 / 貼上 / 儲存 | |
| More options | 更多選項 | |
| device / hardware device | 裝置 / 硬體裝置 | |
| firmware | 韌體 | |
| plugin | 外掛程式 | |
| log / log file | 日誌 / 日誌檔案 | |
| crash report | 當機報告 | |
| Downloads (Android folder) | 「下載」 | |
| two-factor authentication | 雙重驗證 | |
| one-time password | 一次性密碼 | |
| Google Authenticator code | Google Authenticator 驗證碼 | |
| about {} minutes/hours/days | 大約 {} 分鐘 / 大約 {} 小時 / 大約 {} 天 | glued into 「{}前」 / 「{}後」 |
| theme / color theme | 主題 / 色彩主題 | |
| Weak / Medium / Strong / Very Strong | 弱 / 中 / 強 / 非常強 | password strength |
| master public key / master private key | 主公鑰 / 主私鑰 | follows 主金鑰 |
| seed extension / custom words | 助記詞擴充 / 自訂字詞 | 以自訂字詞擴充助記詞 (擴充, Taiwan usage) |
| incoming / inbound liquidity | 入帳流動性 | |
| Technical properties | 技術屬性 | section header |
| Short channel ID / SCID alias | 短通道 ID / SCID 別名 | |
| funding outpoint | 注資輸出點 | |
| payment hash / routing hints / fallback address | 付款雜湊 / 路由提示 / 備用位址 | |
| Cooperative close / Request force-close / Local force-close | 合作關閉 / 請求強制關閉 / 本地強制關閉 | close methods |
| just-in-time channel | 即時通道 | |
| biometric authentication | 生物辨識驗證 | |
| co-signer (person, counted) | 共同簽署者, 第 %1 位…（共 %2 位） | |
| Ok (button) | 確定 | |
| Copied! / Share | 已複製！ / 分享 | |
| Finalize... (tx) | 定案... | not 完成 (= Done) |
| legacy / wrapped SegWit / native SegWit | 傳統 / 包裝 SegWit / 原生 SegWit | script types |
| Text size / As on the phone / %1 % (Settings › Appearance) | 文字大小 / 與手機相同 / %1% | no space before %: "125%" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | 圖示主題 / 琥珀絲線 / 編織線條 / 緞帶 / 實心剪影 / 每天一個新主題 | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | 分享完整日誌檔案 | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
