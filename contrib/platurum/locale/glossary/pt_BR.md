# Portuguese (Brazil) (pt_BR) glossary

Source of the terms: Electrum's existing Brazilian Portuguese catalog (`electrum.po`, pt_BR); where it has none, the
usual term of Brazilian wallet apps.

## Conventions

- **Address**: "você" / "seu, sua" (as the existing catalog does everywhere). Polite "Por favor, …" only where the
  English has "Please". Never "tu", never "o senhor".
- **Buttons and menu items**: infinitive ("Abrir canal", "Fechar canal", "Salvar", "Cancelar", "Importar",
  "Conectar", "Escanear", "Permitir"). Short confirmation button "Ok" stays "Ok" (catalog).
- **Setting titles** (switches): infinitive phrase, no final period ("Atualizar o grafo da rede em segundo plano",
  "Enviar troco para a Lightning"). A setting's long description may use the 3rd person ("Envia…", "Permite…").
- **Progress texts**: gerund ("Conectando…", "Coletando o log...", "Verificando o destinatário...").
- **Status after a colon** ("Proxy: enabled"): lower-case masculine singular participle/adjective, no article:
  "ativado", "desativado", "conectado" (as the catalog's NetworkOverview does).
- **Instructions in sentences**: imperative with "você" forms ("Tente novamente", "Escaneie um código QR.",
  "Toque em Receber").
- **Never translated** (Latin letters as is): sat, sats, BTC, mBTC, msat, Lightning, Lightning Network, Bitcoin,
  Electrum, Tor, LNURL, PSBT, BOLT11, xpub, SegWit, CPFP, RBF, Nostr, HTLC, TrustedCoin, Mempool, Gossip (in prose), Proxy,
  Backup, Keystore, Pubkey (label), HD, HW, 2FA, on-chain / onchain, Wi-Fi.
- **Articles**: "a Lightning" (a rede), "a Electrum" (as the catalog mostly does), "o Platurum" (o app),
  "a PSBT", "o swap", "o log".
- Time spans of `delta_time_str` ("about {} days") go into "{} atrás" / "em {}": "cerca de {} dias",
  "mais de {} anos".
- Plural formula `n > 1`: the singular form is also used for 0 ("0 canal"), so form 0 always keeps the number.

## Terms

| English | Portuguese (Brazil) | note |
|---|---|---|
| wallet | carteira | catalog |
| wallet details | Detalhes da carteira | page title, catalog |
| wallet file | arquivo da carteira | catalog |
| watching-only / watch-only | somente consulta | catalog; "Carteira somente para consulta" |
| keystore | Keystore | catalog keeps it |
| cosigner / co-signer | cossignatário | catalog (also "co-signatário") |
| multisig wallet | carteira multi-assinada | catalog |
| seed | semente | catalog |
| seed phrase | frase de semente | catalog |
| seed extension / custom words | extensão da semente / palavras personalizadas | catalog |
| passphrase | frase secreta | catalog |
| password | senha | |
| biometric authentication | autenticação biométrica | |
| private key / public key | chave privada / chave pública | catalog |
| master public key | chave pública mestra | catalog |
| address | endereço | |
| address history | Histórico do endereço | |
| transaction | transação | short "tx" after a count = "transação/transações" |
| child / parent transaction | transação filha / transação-pai | catalog |
| funding transaction | transação de financiamento | catalog |
| claim transaction | transação de reivindicação | catalog |
| confirmation | confirmação | short "conf." = "conf." |
| confirmed / unconfirmed | confirmado / não confirmado | |
| local (transaction) | Local | |
| balance | saldo | |
| funds | fundos | |
| amount | quantidade | catalog's label; "valor" in "valor da troca/do swap", "valor do troco" |
| change (output) | troco | catalog |
| fee | taxa | |
| fee rate | taxa por vbyte | a label of the RATE (sat/vB) says "por vbyte" ("Taxa por vbyte", "Taxa antiga por vbyte"): a bare "Taxa" is the fee AMOUNT (round 1, review A-4); in a sentence where the unit is written next to it, "taxa" may stand ("taxa combinada") |
| mining fee | taxa de mineração | catalog |
| fee estimates | estimativas de taxa | catalog |
| Fixed (fee method) | Fixa / FIXA | catalog "Taxa fixa" |
| ETA | Tempo Estimado | catalog |
| Manual | Manual | |
| bump fee | aumentar a taxa | catalog button "Aumentar comissão" |
| broadcast | transmitir | catalog |
| sign | assinar | |
| sweep | importar fundos | catalog ("Importar", "Importar fundos de chaves privadas") |
| invoice | fatura | catalog |
| offer (BOLT12) | oferta | BOLT12 offer (BR-631); «oferta Lightning», «Pagar uma oferta»; not «fatura» |
| payment request | pedido de pagamento | catalog |
| recipient | destinatário | |
| payee | beneficiário | catalog |
| Lightning | Lightning | kept; "a Lightning", "saldo Lightning", "canal Lightning" |
| Lightning Network | Lightning Network | catalog keeps it: "da Lightning Network" |
| on-chain | on-chain | catalog |
| channel | canal | |
| channel backup | backup do canal / backup de canal | catalog |
| open / close a channel | abrir / fechar canal | catalog |
| force-close (verb) | forçar o fechamento | catalog |
| force close (noun) | fechamento forçado | catalog |
| Freeze / Unfreeze (button) | Travar / Destravar | catalog buttons |
| frozen (status) | congelado | catalog |
| capacity | capacidade | |
| liquidity | liquidez | catalog |
| incoming liquidity | liquidez de entrada | catalog |
| can send / can receive | pode enviar / pode receber | catalog |
| node | nó | |
| node id | ID do nó | catalog |
| peer | par | catalog ("%1 pares", "par remoto") |
| trampoline | trampolim | in sentences: "roteamento trampolim", "nó trampolim"; label "Trampoline" (catalog) |
| routing / route | roteamento / rota | |
| gossip | gossip | in prose: "roteamento local (gossip)"; the label `Gossip` (Network page, home chip) = "Mapa da rede", its value line "mapa da rede %1%" |
| network map (gossip) | mapa da rede / mapa da Lightning Network | |
| network graph | grafo da rede | catalog "grafo" |
| swap | swap (o swap); label "Troca" | catalog mixes; sentences use "swap" |
| swap provider | provedor de swap | catalog |
| submarine swap | submarine swap | catalog keeps it |
| Submarine Payments | Pagamentos submarinos | feature name |
| server | servidor | |
| history server | servidor de histórico | catalog |
| lagging (server) | atrasado | |
| block / block header | bloco / cabeçalho de bloco | catalog |
| fork | bifurcação | catalog |
| proxy | Proxy | |
| label (tag) | rótulo | catalog |
| settings / preferences | configurações / preferências | catalog |
| enabled / disabled (status) | ativado / desativado | catalog NetworkOverview |
| enable / disable (action) | ativar / desativar | catalog |
| Turn … on | ativar | |
| QR code | código QR | catalog |
| scan | escanear | catalog |
| clipboard | área de transferência | |
| withdraw (LNURL) | sacar / saque | |
| log / log file | log / arquivo de log | catalog "logs" |
| crash report | relatório de falha | catalog |
| theme / light / dark / system | Tema / Claro / Escuro / Sistema | catalog "Escuro/Claro" |
| currency | moeda | |
| security | segurança | |
| More options | Mais opções | overflow-menu tooltip |
| Done | Concluído | |
| Hide / Show | Ocultar / Mostrar | catalog "Exibir/Ocultar" |
| Copied! | Copiado! | catalog |
| OTP secret | segredo OTP | catalog |
| unmetered network | rede ilimitada | Android pt-BR term |
| in the background | em segundo plano | |
| pairing code | código de pareamento | catalog "pareamento" |
| Text size / As on the phone / %1 % (Settings › Appearance) | Tamanho do texto / Como no celular / %1% | no space before %: "125%" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Tema de ícones / Fio âmbar / Linha trançada / Fita / Silhueta sólida / Um tema novo a cada dia | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Compartilhar arquivo de log completo | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
| Unpaid (status) | Não pago | BR-478: one request, the form of «Pago» (not «Não pagas») |
