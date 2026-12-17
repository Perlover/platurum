# Glossary: Japanese, ja_JP

Rules of this language (follow STYLE.md first):

- **Addressing the user**: polite です/ます style everywhere, as Electrum's existing ja_JP catalog does. Requests end in
  「〜してください」. 「あなた」 is used only where the source needs a possessor to keep the meaning ("your funds" =
  あなたの資金 where it matters); otherwise it is dropped, as is natural in Japanese.
- **Buttons and menu items**: a noun or a する-noun, as the catalog does: 署名, 削除, 共有, 保存, 凍結, 凍結を解除, スキャン,
  接続, 許可, 完了, キャンセル. "..." on a button stays "..." (署名...). Titles and labels are nouns: アドレス履歴, テーマ.
- **Status after a colon** ("Proxy: enabled"): a neutral short noun form 有効 / 無効 / 未承認 / 凍結済み (no gender or
  number in Japanese, the same word fits every subject). Full-width 「：」 at the end of a Japanese sentence or label;
  "Label: {}" keeps the value after 「：」.
- **Punctuation**: 。、：？！ full-width; parentheses （ ） around Japanese text, ASCII ( ) around Latin/technical text;
  "..." and "…" kept as in the source.
- **Latin letters, never translated**: sat, sats, BTC, mBTC, msat, Electrum, Tor, LNURL, PSBT, BOLT11, xpub, SegWit,
  CPFP, RBF, HTLC, CSV, Nostr, PIN, OTP, Wi-Fi, TrustedCoin, Google Authenticator, Mempool (as the catalog keeps it
  as a fee-method name), the app's own name.
- **Lightning**: the existing catalog consistently writes 「ライトニング」 (Lightning Network = ライトニングネットワーク,
  Lightning invoice = ライトニングの請求書, Lightning channel = ライトニングチャネル). New strings follow it.
- Counters with numbers, written without a space: {}ブロック, {}承認, {}件のトランザクション, {}個のノード,
  %1ピア, %1チャネル, %1個の単語; time: 約{}分, {}前, {}後. Japanese has one plural form: the count placeholder is
  always kept.
- Section headers of the history list: 今日 / 昨日 / 今週 / 今月 / 更に前 ("Earlier this week" = 今週).

| English | Japanese | note |
|---|---|---|
| wallet | ウォレット | catalog |
| wallet file | ウォレットファイル | catalog |
| wallet details | ウォレット詳細 | catalog |
| watching-only / watch-only | 閲覧専用 | catalog |
| keystore | キーストア | catalog |
| cosigner / co-signer | 共同署名者 | catalog |
| seed | シード | catalog; seed phrase = シードフレーズ |
| seed word(s) | 単語 | "save these 12 words" = この 12 個の単語 |
| seed extension / custom words | 拡張シード / 独自の単語 | catalog |
| passphrase | パスフレーズ | |
| password | パスワード | catalog |
| private key | 秘密鍵 | |
| public key / pubkey | 公開鍵 | catalog |
| PIN | PIN | |
| address | アドレス | catalog |
| transaction | トランザクション | catalog's majority form (取引 also appears; new strings use トランザクション) |
| child transaction | 子トランザクション | |
| funding transaction | 入金トランザクション | catalog |
| claim transaction | 請求トランザクション | catalog |
| commitment transaction | コミットメントトランザクション | catalog |
| confirmation | 承認 | catalog: {} 承認, 承認待ち |
| confirmed / unconfirmed | 承認済み / 未承認 | catalog (the status label "Unconfirmed" is 未検証 in the old catalog) |
| local (transaction) | ローカル | catalog |
| block | ブロック | {} ブロック |
| block header | ブロックヘッダー | |
| fork / fork detection | フォーク / フォーク検出 | |
| fee | 手数料 | catalog |
| mining fee | 採掘手数料 | catalog |
| fee rate / feerate | 手数料率 | catalog |
| ETA | 見積もり時間 | catalog |
| mempool | Mempool / メモリープール | Mempool as a method name; メモリープール in sentences |
| bump fee | 手数料を増額 | catalog |
| cancel transaction | トランザクションをキャンセル | catalog |
| broadcast | ブロードキャスト | catalog |
| sign | 署名 | catalog |
| sweep | スイープ | catalog |
| amount | 金額 | catalog |
| balance | 残高 | catalog |
| change (coins) | お釣り | catalog |
| on-chain | オンチェーン | catalog |
| Lightning | ライトニング | catalog |
| Lightning Network | ライトニングネットワーク | catalog |
| network map / network graph | ネットワークマップ / ネットワークグラフ | "map of the Lightning Network" = ライトニングネットワークのマップ |
| route / routing | ルート / ルーティング | |
| gossip | ゴシップ | in prose: "ローカルルーティング（ゴシップ）"; the label `Gossip` (Network page, home chip) = "ネットワークマップ", its value line "ネットワークマップ %1%" (BR-196) |
| trampoline / trampoline routing | トランポリン / トランポリンルーティング | catalog |
| trampoline node | トランポリンノード | |
| channel | チャネル | catalog |
| channel backup | チャネルのバックアップ | catalog |
| static channel backup | 静的チャネルバックアップ | |
| open a channel | チャネルをオープン | catalog: チャネルのオープン |
| close a channel | チャネルをクローズ | catalog |
| force-close | 強制クローズ | catalog |
| capacity | 容量 | catalog |
| liquidity / incoming liquidity | 流動性 / 受信流動性 | catalog: 流動性 |
| can send / can receive | 送信可能 / 受け取り可能 | catalog |
| Paid! | 支払い済み！ | full-width ！ after Japanese text (BR-478) |
| Connected / Disconnected / Connecting (status) | 接続済み / 未接続 / 接続中 | BR-478: a status, not the event «接続されました» |
| node | ノード | catalog |
| node id | ノードID | catalog |
| peer / remote peer | ピア / リモートピア | catalog |
| swap | スワップ | catalog (as a short tag 交換) |
| submarine swap | サブマリンスワップ | catalog |
| Submarine Payments | サブマリン支払い | |
| swap provider | スワッププロバイダー | |
| reverse swap / forward | リバース / フォワード | |
| invoice | 請求書 | catalog |
| offer (BOLT12) | オファー | BOLT12 offer (BR-631); «ライトニングのオファー», «オファーの支払い»; not 請求書 |
| payment request | 支払い請求 | catalog |
| just-in-time channel | ジャストインタイムチャネル | |
| withdraw / withdrawal (LNURL) | 引き出し | |
| preimage | プレイメージ | catalog |
| frozen | 凍結済み | catalog |
| Freeze / Unfreeze | 凍結 / 凍結を解除 | catalog |
| label | ラベル | catalog |
| server | サーバー | catalog writes both サーバ / サーバー; new strings use サーバー |
| history server | 履歴サーバー | |
| auto-connect | 自動接続 | |
| proxy | プロキシ | catalog |
| settings / preferences | 設定 | catalog |
| enabled / disabled | 有効 / 無効 | catalog |
| Enable / Disable (button) | 有効にする / 無効にする | |
| plugin | プラグイン | catalog |
| Nostr relay | Nostrリレー | catalog |
| crash report | クラッシュレポート | |
| log / log file | ログ / ログファイル | |
| biometric authentication | 生体認証 | |
| theme / system / light / dark | テーマ / システム / ライト / ダーク | |
| reserve (output tag) | リザーブ | catalog: リザーブ |
| billing (output tag) | 請求 | catalog |
| mine (input/output tag) | 自分 | |
| accounting (tag) | 会計 | |
| More options | その他のオプション | |
| Scan | スキャン | |
| Done | 完了 | |
| Hide / Show | 非表示 / 表示 | |
| Allow | 許可 | |
| Discard | 破棄 | |
| Keep | 維持 | |
| Copied! | コピーしました！ | |
| Text size / As on the phone / %1 % (Settings › Appearance) | 文字サイズ / スマートフォンと同じ / %1% | no space before %: "125%" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | アイコンのテーマ / 琥珀の糸 / 編み線 / リボン / 塗りつぶしシルエット / 毎日新しいテーマ | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | 完全なログファイルを共有 | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
