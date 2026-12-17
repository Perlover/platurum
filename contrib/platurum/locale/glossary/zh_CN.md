# Glossary: Chinese (Simplified), zh_CN

Rules of this language (follow STYLE.md first):

- **Addressing the user**: polite 「您」 everywhere (as Electrum's existing zh_CN catalog does); 「你」 is not used in new strings.
- **Buttons**: a short imperative verb or verb phrase, no 「请」: 发送, 接收, 打开通道, 冻结, 扫描, 连接, 允许, 完成.
  Titles and labels are nouns: 钱包详情, 地址历史, 主题.
- **Status after a colon** ("Proxy: enabled"): the neutral short status form 已启用 / 已停用 / 未确认 (Chinese has no
  gender or number, the same word fits every subject). Full-width colon 「：」 inside Chinese text.
- **Punctuation**: full-width 。，：？！（） and 「“”」 quotes; ellipsis 「……」 for "..." and "…".
- **Latin letters, never translated**: sat, sats, BTC, mBTC, msat, Electrum, Tor, LNURL, PSBT, BOLT11, xpub,
  SegWit, CPFP, RBF, HTLC, Nostr, PIN, OTP, Wi-Fi, TrustedCoin, the app's own name.
- **Lightning**: written as Electrum's existing zh_CN catalog does, so old and new strings agree: 「闪电网络」 (Lightning,
  Lightning Network, Lightning payments = 闪电网络付款, Lightning network graph = 闪电网络图); the short form 「闪电」 only
  where the catalog uses it (闪电通道 for a Lightning channel). No space between 闪电网络 and Chinese neighbours.
- Measure words with counts: 个区块, 个确认, 笔交易, 个通道, 个节点, 个单词.

| English | Chinese (Simplified) | note |
|---|---|---|
| wallet | 钱包 | |
| wallet file | 钱包文件 | |
| wallet details | 钱包详情 | Electrum catalog |
| watching-only / watch-only wallet | 仅供监视 / 仅供监视的钱包 | Electrum catalog |
| keystore | 密钥库 | |
| cosigner / co-signer | 联合签名人 | |
| seed | 助记词 | also "seed phrase"; BIP39/SLIP39 seed = BIP39/SLIP39 助记词 |
| seed word(s) | 单词 | "save these 12 words" = 这 12 个单词 |
| passphrase | 附加密码 | Electrum catalog |
| password | 密码 | |
| private key | 私钥 | |
| PIN | PIN 码 | |
| address | 地址 | |
| transaction | 交易 | counted with 笔: 3 笔交易 |
| child transaction | 子交易 | |
| confirmation | 确认 | {} 个确认; "conf." = 个确认 |
| confirmed / unconfirmed | 已确认 / 未确认 | |
| local (transaction) | 本地 | |
| block | 区块 | {} 个区块 |
| block header | 区块头 | |
| fork / fork detection | 分叉 / 分叉检测 | |
| mempool | 内存池 | |
| balance | 余额 | |
| amount | 金额 | |
| fee | 手续费 | |
| fee rate | 手续费率 | |
| fee estimates | 手续费估算 | |
| bump fee | 追加手续费 | |
| on-chain | 链上 | "On-chain only" = 仅链上 |
| frozen | 已冻结 | status |
| Freeze / Unfreeze | 冻结 / 解冻 | buttons |
| send / receive / pay | 发送 / 接收 / 支付 | buttons; never swap |
| payment | 付款 | |
| invoice | 发票 | |
| offer (BOLT12) | 报价 | BOLT12 offer (BR-631); «闪电网络报价», «支付报价»; not 发票 |
| payment request | 支付请求 | |
| recipient | 收款方 | |
| sign / signature | 签名 | |
| fully signed | 已完全签名 | |
| broadcast | 广播 | |
| sweep | 扫入钱包 | Electrum catalog |
| label | 标签 | |
| fiat currency | 法币 | "Currency" (fiat picker) = 货币 |
| base unit | 基本单位 | |
| channel | 通道 | |
| channel backup | 通道备份 | |
| static channel backup | 静态通道备份 | |
| open a channel | 打开通道 | "open a channel to you" = 向您打开通道 |
| close a channel | 关闭通道 | |
| force-close | 强制关闭 | |
| CSV delay | CSV 延迟 | |
| capacity | 容量 | |
| liquidity | 流动性 | |
| can send / can receive | 可发送 / 可接收 | |
| node | 节点 | |
| node id | 节点 ID | |
| peer | 对等节点 | "remote peer" = 远端节点 |
| remote node | 远端节点 | |
| trampoline | 蹦床 | |
| trampoline routing | 蹦床路由 | |
| trampoline node | 蹦床节点 | |
| gossip | Gossip 协议 | in prose: "本地路由（Gossip 协议）"; the label `Gossip` (Network page, home chip) = "网络地图", its value line "网络地图 %1%" |
| local routing | 本地路由 | |
| route / path | 路由 / 路径 | |
| network graph | 网络图 | |
| Lightning / Lightning Network | 闪电网络 | Electrum catalog; "[Lightning]" = [闪电网络] |
| Lightning channel | 闪电通道 | Electrum catalog short form |
| Lightning payment / Lightning invoice | 闪电网络付款 / 闪电网络发票 | Electrum catalog |
| map of the Lightning Network / network map | 闪电网络地图 / 网络地图 | |
| swap | 互换 | |
| submarine swap | 潜水艇互换 | |
| preimage | 原像 | |
| funding transaction | 入资交易 | |
| server | 服务器 | |
| history server | 历史服务器 | |
| lagging (server) | 滞后 | |
| proxy | 代理 | |
| auto-connect | 自动连接 | |
| settings / preferences | 设置 / 偏好设置 | |
| enabled / disabled | 已启用 / 已停用 | status |
| Enable / Disable | 启用 / 停用 | buttons |
| Show / Hide | 显示 / 隐藏 | |
| Show password / Hide password | 显示密码 / 隐藏密码 | |
| Hide seed | 隐藏助记词 | |
| Scan / Scan QR code | 扫描 / 扫描二维码 | |
| QR code | 二维码 | |
| Connect / Connecting… | 连接 / 正在连接…… | |
| Ok / OK | 确定 | |
| Cancel | 取消 | |
| Done | 完成 | |
| Open / Discard | 打开 / 丢弃 | |
| Save to wallet | 保存到钱包 | |
| Copied! | 复制成功！ | Electrum catalog |
| Allow | 允许 | |
| More / More options | 更多 / 更多选项 | |
| Recent | 最近 | |
| Theme / Light / Dark / System | 主题 / 浅色 / 深色 / 系统 | |
| log / log file | 日志 / 日志文件 | |
| Share | 分享 | NOT 碎片 (that is a Shamir share) |
| crash report | 崩溃报告 | |
| Downloads (Android folder) | “下载” | |
| two-factor / OTP secret | 双因子认证 / OTP 密钥 | |
| Google Authenticator code | Google 身份验证器验证码 | |
| about {} minutes/hours/days | 大约 {} 分钟 / 大约 {} 小时 / 大约 {} 天 | no 内: it is glued to 「{} 前」 / 「在 {} 内」 |
| Text size / As on the phone / %1 % (Settings › Appearance) | 文字大小 / 与手机相同 / %1% | no space before %: "125%" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | 图标主题 / 琥珀丝线 / 编织线条 / 丝带 / 实心剪影 / 每天一个新主题 | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | 分享完整日志文件 | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
| Paid! | 已支付！ | full-width ！ after Chinese text (BR-478) |
