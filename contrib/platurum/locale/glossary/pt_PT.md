# Portuguese (Portugal) (pt_PT) glossary

Source of the terms: Electrum's existing European Portuguese catalog (`electrum.po`, pt_PT); where it has none, the
usual term of Portuguese (Portugal) wallet apps.

## Conventions

- **Address**: formal 3rd person without a pronoun, as the catalog does ("Tem a certeza que quer…", "a sua carteira",
  "Introduza…", "Se perder a sua semente…"). Never "tu"; "você" is not written. "para si" / "consigo" where a pronoun
  is unavoidable. "Por favor, …" only where the English has "Please".
- **Buttons and menu items**: infinitive ("Abrir canal", "Fechar canal", "Guardar", "Congelar", "Exportar",
  "Cancelar"). Confirmation button "Ok"/"OK" = "OK" (catalog).
- **Instructions inside sentences**: formal imperative ("Introduza", "Selecione", "Tente novamente", "Verifique").
- **Setting titles** (switches): infinitive phrase, no final period ("Usar encaminhamento trampolim", "Enviar o troco
  para a Lightning").
- **Progress texts**: "a" + infinitive, European style ("A sincronizar...", "A conectar...", "A recolher o registo...").
- **Status after a colon** ("Proxy: enabled"): lower-case masculine singular participle, no article: "ativado",
  "desativado" (catalog "proxy ativado"); the connection status says "ligado" / "desligado" (BR-478, row below).
- **Never translated** (Latin letters as is): sat, sats, BTC, mBTC, msat, satoshis, Lightning, Bitcoin, Electrum, Tor,
  LNURL, PSBT, BOLT11, BOLT-08, xpub, SegWit, CPFP, RBF, Nostr, HTLC, SCID, UTXO, OP_RETURN, SIGHASH_*, TrustedCoin,
  Google Authenticator, Mempool (fee method), Wi-Fi, on-chain, gossip (in prose), dust, multisig, keystore, plugin, proxy.
- **Lightning**: kept in Latin letters (the catalog keeps it: "fatura Lightning"); "a Lightning" (the network),
  "a rede Lightning" for "the Lightning Network", "saldo Lightning", "canal Lightning".
- **Articles**: "o Electrum" (catalog), "o Platurum" (the app), "o swap", "a PSBT", "o registo".
- Time spans of `delta_time_str` go into "há {}" / "dentro de {}": "cerca de {} dias", "mais de {} anos".
- Plural formula `n != 1`: form 0 only for n = 1, form 1 for 0 and 2+. The count is kept in both forms.
- Spelling: European Portuguese after AO90 (ação, ativo, deteção, receção, ficheiro, ecrã, registo, transferir).

## Terms

| English | Portuguese (Portugal) | note |
|---|---|---|
| wallet | carteira | catalog |
| wallet details | Detalhes da carteira | page title |
| wallet file | ficheiro da carteira | catalog |
| watching-only wallet | carteira apenas para visualização | catalog |
| keystore | keystore | kept (technical) |
| cosigner | cossignatário | catalog |
| multisig / multi-signature wallet | carteira multisig / carteira multi-assinaturas | catalog "Carteira multi-assinaturas" |
| seed | semente | catalog |
| seed phrase | frase semente | catalog |
| seed extension | extensão da semente | catalog |
| passphrase | frase-passe | catalog |
| password | palavra-passe | catalog |
| PIN | PIN | catalog |
| private key / public key | chave privada / chave pública | catalog |
| master key / master public key | chave mestra / chave pública mestra | catalog |
| derivation path | caminho de derivação | |
| script type | tipo de script | |
| address | endereço | catalog |
| receive addresses | endereços de receção | the user's own receiving addresses |
| change address | endereço de troco | catalog |
| change (output) | troco | catalog |
| transaction | transação | catalog; short "tx" after a count = "transação/transações" |
| parent / child transaction | transação-pai / transação filha | catalog |
| funding transaction | transação de financiamento | |
| claim transaction | transação de reivindicação | |
| refund transaction | transação de reembolso | |
| input / output | entrada / saída | catalog |
| confirmation | confirmação | catalog; "conf." stays |
| unconfirmed | não confirmado | catalog |
| local (transaction) | Local | catalog |
| balance | saldo | catalog |
| funds | fundos | catalog |
| amount | quantia | catalog |
| coins | moedas | catalog |
| fee | taxa | catalog in sentences; the bare label "Fee" stays "Comissão" (catalog) |
| fee rate / feerate | taxa por vbyte | the sat/vB rate, never the fee amount |
| mining fee | taxa de mineração | catalog |
| relay fee | taxa de retransmissão | |
| fee estimates | estimativas de taxas | |
| Fixed / FIXED (fee method) | Fixa / FIXA | catalog "Taxa fixa" |
| ETA (fee method) | Tempo estimado | |
| bump fee | aumentar a taxa | catalog button "Aumentar comissão" |
| Old fee / New fee | Taxa anterior / Nova taxa | bump and cancel dialogs |
| broadcast | transmitir | catalog |
| sign / verify | assinar / verificar | catalog |
| sweep | varrer / varrimento | catalog |
| invoice | fatura | catalog |
| offer (BOLT12) | oferta | BOLT12 offer (BR-631); «oferta Lightning», «Pagar uma oferta»; not «fatura» |
| payment request / request | pedido de pagamento / pedido | catalog |
| paid / unpaid | pago / não pago | catalog |
| expired / expiry | caducou / validade | catalog "Caducou"; "Expiry" is the label |
| payee / recipient | beneficiário / destinatário | |
| channel | canal | catalog |
| channel backup | cópia de segurança do canal | catalog |
| open / close a channel | abrir / fechar canal | catalog |
| force-close (verb) | forçar o fecho | |
| force close (noun) | fecho forçado | |
| cooperative close | fecho cooperativo | |
| delete channel | eliminar canal | |
| Freeze / Unfreeze | Congelar / Descongelar | catalog "Congelar" |
| frozen | congelado | catalog "O endereço está congelado" |
| capacity | capacidade | catalog |
| liquidity | liquidez | |
| can send / can receive | pode enviar / pode receber | catalog |
| node / node ID | nó / ID do nó | catalog |
| remote node ID | ID do nó remoto | catalog |
| short channel ID | ID curto do canal | |
| peer | par | catalog ("Conectado a {} pares", "par remoto") |
| connect / connected | conectar / conectado | catalog |
| Connected / Disconnected / Connecting (status: Home chip, Settings, server) | Ligado / Desligado / A ligar | BR-478: the status words of European Portuguese (as Android pt-PT); verbs in sentences keep "conectar" |
| trampoline | trampolim | "encaminhamento trampolim", "nó trampolim" |
| routing / route / path | encaminhamento / rota / caminho | catalog "Encaminhamento", "A calcular rota..." |
| gossip | gossip | kept in prose: "encaminhamento local (gossip)"; the label `Gossip` (Network page, home chip) = "Mapa da rede", its value line "mapa da rede %1%" |
| Lightning Network map / network map | mapa da rede Lightning / mapa da rede | |
| network graph | grafo da rede | |
| swap | swap (o swap) | |
| Swap (button) | Trocar | the button on the Channels tab that opens the swap (BR-478); the noun in sentences stays "swap" |
| submarine swap | swap submarino | |
| Submarine Payments | Pagamentos submarinos | feature name |
| swap provider / swap server | fornecedor de swap / servidor de swap | |
| Nostr relay | relé Nostr | |
| server / history server | servidor / servidor de histórico | catalog |
| auto-connect | conexão automática | |
| lagging (server) | atrasado | |
| block / block header | bloco / cabeçalho de bloco | |
| fork / chain split | bifurcação / divisão da cadeia | |
| proxy | proxy | catalog |
| label | etiqueta | catalog |
| settings / preferences | definições / preferências | catalog |
| enabled / disabled | ativado / desativado | catalog |
| enable / disable | ativar / desativar | catalog |
| QR code / scan | código QR / ler | catalog "código QR" |
| clipboard | área de transferência | catalog |
| file | ficheiro | catalog |
| download / Downloads folder | transferir / Transferências | |
| log | registo | catalog "Ver registo" |
| crash report | relatório de falhas | catalog |
| hardware device | dispositivo de hardware | |
| pair / pairing | parear / pareamento | catalog "Não parear" |
| firmware | firmware | catalog |
| two-factor authentication | autenticação de dois fatores | |
| share (SLIP39) | partilha | catalog "semente / partilha" |
| mnemonic | mnemónica | |
| checksum | soma de verificação | |
| withdraw (LNURL) | levantar / levantamento | |
| Success! | Concluído! | catalog "Success" = "Concluído" |
| Timeout | Tempo esgotado | |
| More options | Mais opções | overflow-menu tooltip |
| Edit | Editar | catalog "Editar {}" |
| search | procurar | catalog "Find" = "Procurar" |
| Weak / Medium / Strong / Very Strong | Fraca / Média / Forte / Muito forte | password strength (a segurança) |
| unmetered network | rede sem limite de dados | |
| in the background | em segundo plano | |
| slider | cursor | |
| preimage | pré-imagem | Lightning payment |
| payment hash | hash do pagamento | |
| chain tips | pontas da cadeia | network page |
| just-in-time channel | canal just-in-time | technical term (LSP), kept |
| Max Forward / Max Reverse (swap provider) | Máximo direto / Máximo inverso | forward = on-chain→Lightning |
| Theme: System / Light / Dark | Sistema / Claro / Escuro | |
| Paste / Scan (buttons) | Colar / Ler | |
| Share | Partilhar | |
| Copied! | Copiado! | |
| provider (LNURL, swap, exchange rate) | fornecedor | |
| incoming / inbound liquidity | liquidez de entrada | |
| mine (address suffix) | meu | "(meu)" after an address |
| Billing (2FA) | Faturação | |
| Text size / As on the phone / %1 % (Settings › Appearance) | Tamanho do texto / Como no telemóvel / %1% | no space before %: "125%" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Tema de ícones / Fio âmbar / Linha entrançada / Fita / Silhueta sólida / Um tema novo todos os dias | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Partilhar ficheiro de registo completo | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
