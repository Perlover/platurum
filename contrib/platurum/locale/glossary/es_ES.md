# Glosario español de España (es_ES)

Fuente de los términos: el catálogo español existente de Electrum (`electrum.po`, es_ES); donde falta o es claramente
erróneo, el término habitual de las apps de carteras en España (se indica en la nota).

## Reglas generales

- **Trato al usuario**: de "usted", como la mayoría del catálogo ("su cartera", "¿Está seguro?", "Introduzca…",
  "Si pierde su semilla…"). El catálogo mezcla a veces el "tú"; en los textos nuevos, siempre "usted".
- **Botones y entradas de menú**: infinitivo, como el catálogo ("Abrir canal", "Cerrar canal", "Congelar", "Copiar",
  "Pegar", "Guardar", "Escanear código QR", "Incrementar comisión"). "Ok" → "Aceptar" (catálogo: "OK" → "Aceptar").
- **Títulos y etiquetas**: sustantivo ("Ajustes", "Detalles de la cartera", "Historial de la dirección").
- **Preguntas y exclamaciones**: con signo de apertura ("¿Está seguro?", "¡Copiado!").
- **Estado tras dos puntos** ("Proxy: enabled"): participio en masculino singular y minúscula, forma neutra que vale
  tras cualquier etiqueta ("habilitado", "deshabilitado", "sin confirmar"); el catálogo usa "deshabilitado" en la
  página de red, por eso la pareja es "habilitado / deshabilitado".
- **Errores breves**: "No se pudo + infinitivo" ("No se pudo conectar: {}", "No se pudo guardar el registro").
- **Quedan en letras latinas y no se traducen**: sat, sats, BTC, mBTC, msat, Electrum, Tor, LNURL, PSBT (masculino:
  "el PSBT"), BOLT11, BOLT-08, xpub, SegWit, CPFP, RBF, Nostr, HTLC, SCID, OpenAlias/Openalias, TrustedCoin,
  Google Authenticator, BIP32, BIP39, SLIP39, SOCKS4/SOCKS5, Wi-Fi, Qt, PyQt, el nombre de la app (Platurum).
- **Lightning** queda "Lightning" (el catálogo no lo traduce): "red Lightning", "canal Lightning", "saldo Lightning".
- **On-chain**: en frases, "on-chain" (catálogo: "fondos on-chain", "al menos {} on-chain"); como etiqueta o valor
  suelto, "En cadena" (catálogo: "Onchain" → "En cadena"; la variante "En-cadena" no se usa en textos nuevos).
- Puntos suspensivos "..." o "…" tal como en el original.

## Términos

| English | Español (España) | nota |
|---|---|---|
| wallet | cartera | catálogo (también "billetera", minoritario; usar "cartera") |
| wallet file | archivo de la cartera | catálogo |
| wallet details | Detalles de la cartera | |
| watching-only / watch-only wallet | cartera de solo lectura; estado: "solo lectura" | catálogo ("sólo lectura"; sin tilde según la norma actual) |
| HD / HW (etiquetas) | HD / HW | |
| hardware device | dispositivo de hardware | catálogo |
| keystore | almacén de claves | catálogo |
| cosigner / co-signer | cofirmante | catálogo (mayoritario) |
| multisig / multi-sig | multifirma | catálogo |
| seed | semilla | catálogo |
| seed phrase | frase semilla | catálogo |
| custom words (seed extension) | palabras personalizadas | catálogo |
| passphrase | frase de contraseña | catálogo ("Passphrases" → "Frase de contraseña") |
| password | contraseña | catálogo |
| private key | llave privada | catálogo (páginas QML: "Llave privada") |
| public key / pubkey | llave pública | catálogo |
| master public key | llave pública maestra | catálogo |
| master key | llave maestra | catálogo |
| derivation path | ruta de derivación | catálogo |
| script type | tipo de script | catálogo |
| channel | canal | catálogo |
| channel backup | copia de seguridad del canal; plur. copias de seguridad de los canales | catálogo |
| static channel backup | copia de seguridad estática de canales | catálogo |
| open channel | Abrir canal | catálogo |
| close channel | Cerrar canal | catálogo |
| force-close (noun) | cierre forzado | catálogo |
| force-close (verb) | forzar el cierre | catálogo ("¿Forzar cierre de canal?") |
| recoverable channels | canales recuperables | catálogo |
| node | nodo | catálogo |
| node id | ID de nodo | catálogo |
| node name / alias | nombre del nodo | catálogo |
| peer | par; plur. pares | catálogo ("Conectado a {} pares") |
| remote peer | par remoto | catálogo |
| trampoline | trampolín | catálogo |
| trampoline node | nodo trampolín | |
| trampoline routing | enrutamiento trampolín | catálogo usa "enrutamiento" |
| routing / route | enrutamiento / ruta | catálogo |
| local routing | enrutamiento local | |
| gossip | gossip | en frases: "enrutamiento local (gossip)"; la etiqueta `Gossip` (página Red, chip de inicio) = "Mapa de la red", su línea de valor "mapa de la red %1%"; el catálogo "Chismes" es un calco |
| network graph | grafo de la red | |
| map of the Lightning Network | mapa de la red Lightning | |
| Lightning Network | red Lightning | catálogo |
| swap | swap (masculino) | catálogo ("Comisión del swap", "proveedor de swap") |
| Open Channel (button, title) | Abrir canal | BR-478: sentence case, not the catalog's «Abrir Canal»; a sentence that names the button quotes it the same: «Abrir canal» |
| Swap (button) | Intercambiar | the button on the Channels tab that opens the swap (BR-478); the noun in sentences stays "swap" |
| submarine swap | swap submarino | catálogo |
| swap provider | proveedor de swap | catálogo |
| swap server | servidor de swap | |
| fee | comisión | catálogo |
| fee rate | tasa de comisión | catálogo ("Feerate" → "Tasa de comisión") |
| mining fee | comisión de minería | catálogo ("comisiones de minería") |
| bump fee | Incrementar comisión | catálogo |
| mempool | mempool (femenino: "la mempool") | catálogo deja "Mempool" |
| invoice | factura | catálogo |
| offer (BOLT12) | oferta | BOLT12 offer (BR-631); «oferta Lightning», «Pago de una oferta»; not «factura» |
| payment request | solicitud de pago | catálogo |
| request (noun) | solicitud | catálogo |
| preimage | preimagen | catálogo |
| address | dirección | catálogo |
| change (of a transaction) | cambio | catálogo ("direcciones de cambio") |
| change address | dirección de cambio | catálogo |
| transaction | transacción | catálogo |
| tx (abreviatura) | transacción / transacciones | catálogo ("tx" → "transacción") |
| child transaction | transacción hija | catálogo ("Transacción hija paga por el padre") |
| funding transaction | transacción de financiación | catálogo |
| claim transaction | transacción de reclamación | catálogo |
| refund transaction | transacción de reembolso | |
| input / output | entrada / salida | catálogo |
| confirmation | confirmación; abrev. "conf." | catálogo |
| confirmed / unconfirmed | confirmado / sin confirmar | catálogo |
| block | bloque | catálogo |
| block header | encabezado de bloque | catálogo |
| fork detection | detección de bifurcaciones | catálogo |
| lagging (server) | rezagado | catálogo ("está rezagado") |
| history server | servidor de historial | catálogo |
| frozen | congelado | catálogo |
| Freeze / Unfreeze | Congelar / Descongelar | catálogo |
| balance | saldo | catálogo |
| amount | cantidad | catálogo ("Amount" → "Cantidad") |
| capacity | capacidad | catálogo |
| receiving / sending capacity | capacidad de recepción / de envío | |
| liquidity | liquidez | catálogo |
| incoming / inbound liquidity | liquidez entrante | catálogo |
| can send / can receive | Puede enviar / Puede recibir | catálogo |
| send / receive / pay | Enviar / Recibir / Pagar | catálogo |
| recipient | destinatario | catálogo |
| withdraw (LNURL) | retirar / retiro | catálogo ("Retiro Lightning") |
| server | servidor | catálogo |
| proxy | proxy | catálogo |
| label | etiqueta | catálogo |
| <no label> | <sin etiqueta> | |
| settings / preferences | Ajustes | catálogo |
| enabled / disabled (estado) | habilitado / deshabilitado | catálogo ("proxy habilitado", "deshabilitado") |
| enable / disable (botón) | Habilitar / Deshabilitar | catálogo ("Habilitar redondeo…") |
| turn on / turn off | activar / desactivar | |
| broadcast | transmitir / transmisión | catálogo |
| sign / signed | firmar / firmado | catálogo |
| sign/verify message | Firmar/verificar mensaje | catálogo ("Firmar", "Verificar") |
| sweep | barrer / barrido | catálogo ("Barrer llaves privadas", "Transacción de barrido") |
| dust limit | límite de polvo | catálogo |
| local (transaction) | local | catálogo |
| crash report | informe de errores | catálogo |
| log / log file | registro / archivo de registro | catálogo ("Ver registro") |
| in the background | en segundo plano | |
| unmetered network | red sin límite de datos | |
| clipboard | portapapeles | catálogo |
| scan | Escanear | catálogo |
| QR code | código QR | catálogo |
| paste / copy | Pegar / Copiar | catálogo |
| Copied! | ¡Copiado! | |
| connect / connecting | Conectar / Conectando… | catálogo |
| connected | conectado | catálogo |
| Done | Listo | |
| Hide / Show | Ocultar / Mostrar | catálogo |
| More options | Más opciones | |
| Allow | Permitir | |
| Discard | Descartar | |
| Theme / Light / Dark | Tema / Claro / Oscuro | |
| Currency / Fiat currency | Moneda / Moneda fiat | catálogo ("Fiat") |
| exchange rate | tasa de cambio | |
| biometric authentication | autenticación biométrica | |
| password strength | Fortaleza | catálogo: "Débil / Medio / Fuerte" |
| share (SLIP39) | participación | catálogo ("Participación SLIP39") |
| group (SLIP39) | grupo | catálogo |
| just-in-time channel | canal just-in-time | término técnico, sin traducir |
| service provider | proveedor de servicios | |
| relay (Nostr) | relay | catálogo ("relay Nostr") |
| OTP secret | secreto OTP | |
| 2FA | 2FA | catálogo |
| billing | facturación | |
| legacy (p2pkh) | legacy (p2pkh) | nombre técnico del tipo de script |
| native / wrapped segwit | segwit nativo / segwit envuelto | |
| Text size / As on the phone / %1 % (Settings › Appearance) | Tamaño del texto / Como en el teléfono / %1 % | no-break space (U+00A0) before %: "125 %" (CLDR) |
| Icon theme / Amber strand / Woven line / Ribbon / Solid silhouette / A new theme every day (Settings › Appearance) | Tema de iconos / Hebra ámbar / Línea trenzada / Cinta / Silueta sólida / Un tema nuevo cada día | the setting and the names of the icon themes (styles of drawing the icons); "theme" as in the "Theme" row above it |
| Share full log file (Settings › Advanced) | Compartir archivo de registro completo | the row under "Share log file", the title of its consent window and its button: the log with nothing anonymised; the words of the "Share log file" row, with "full" |
