"""Platurum (BR-567, plan lnurl-auth v2): logging in to a site with LNURL-auth.

LUD-04 (the login link, the signature of `k1`, the callback and its answer), LUD-05 (the key of a site, derived from the
BIP32 root of the wallet's seed words: `hashingKey = m/138'/0`, HMAC-SHA256(hashingKey, domain) -> four uint32 ->
`linkingKey = m/138'/u1/u2/u3/u4`), LUD-17 (`keyauth://`, made an https URL by the parse).
BR-599 (plan bip39-auth v2): a wallet restored from BIP39 words keeps no words, only its m/138' node (the keystore's
`lud05_xprv`), stored at the restore or by enable_login once the words are checked against the account key.

No Qt here. The keys live only inside sign_login() and enable_login(); only enable_login() writes to disk (the node, once),
and the log lines carry no URL, k1, signature, key, word or passphrase.
"""
import asyncio
import hashlib
import hmac
import json
import re
import unicodedata
import urllib.parse
from typing import NamedTuple, Optional, Tuple

import aiohttp.client_exceptions
from aiohttp_socks import ProxyConnectionError
import electrum_ecc as ecc

from .bip32 import BIP32Node
from .i18n import _
from .keystore import BIP32_KeyStore, LUD05_PURPOSE, LoginNodeMismatch, bip39_to_seed, bip39_is_checksum_valid
from .lnurl import ascii_host, is_openable_url, _raise_on_error_status, LNURLServerError
from .logging import get_logger
from .mnemonic import Mnemonic, calc_seed_type
from .network import Network, HttpRedirectNotFollowed


_logger = get_logger(__name__)

LOGIN_SEED_TYPES = ('standard', 'segwit')  # Electrum seed words (2.0 or later) whose BIP32 root the wallet can rebuild
LOGIN_ACTIONS = ('register', 'login', 'link', 'auth')  # LUD-04's `action`; absent or unknown -> 'login'
LOGIN_TIMEOUT = 45                         # seconds: the callback precedent (util._make_aiohttp_session's default)
MAX_ANSWER_BYTES = 65536                   # the longest answer taken (P2: a longer one is E3)

# BR-598 (plan auth-space v2 D1): what the WHATWG URL parser strips from both ends of a URL first ("C0 control or
# space"); and the classes refused anywhere inside the rest: controls, format characters (bidi marks, zero width),
# surrogates
_LINK_ENDS = ''.join(chr(c) for c in range(0x21))
_HIDDEN_CATEGORIES = ('Cc', 'Cf', 'Cs')
# BR-598 (plan v2 D2): a percent-encoded byte as written in the link: '%' and exactly two ASCII hex digits (no int():
# it takes ' d', '+d' and other digits than ASCII)
_PERCENT_BYTE_RE = re.compile('%[0-9A-Fa-f]{2}')
# RFC 3986: what a path or a query may carry as it is, besides `unreserved` (letters, digits, '-._~': quote() keeps
# them) — sub-delims, ':' '@', and the separators '/' '?'
_URL_SAFE = "!$&'()*+,;=:@/?"


class LoginLinkError(Exception):
    """the link cannot be used for a login (E5); no password is asked and no request is made"""


class LoginRefused(Exception):
    """the wallet's seed words do not rebuild the keys it holds (G1), or its login node is not its own (BR-599 D3)"""


class LoginWordsMismatch(Exception):
    """BR-599 (plan v2 D3): the BIP39 words and passphrase do not make this wallet's root; nothing was stored"""


class LoginNotSaved(Exception):
    """BR-599 (plan v2 D2b): the checked node could not be written; the wallet is as it was"""


class LoginRequest(NamedTuple):
    url: str        # the URL the request goes to: the link's own URL rebuilt with `domain` as its host
    domain: str     # the one domain: shown, hashed for the key (LUD-05), and the host of `url`
    k1: bytes       # 32 bytes to sign
    action: str     # one of LOGIN_ACTIONS


def _idna_forms_agree(host: str) -> bool:
    """N2/N13: for a host that is not ASCII, Python's IDNA 2003 codec (lnurl.ascii_host) and UTS46 (what yarl uses to
    send a request) give the same ASCII name; ASCII hosts never go through IDNA"""
    if host.isascii():
        return True
    try:
        import idna
        return host.encode('idna').decode('ascii') == idna.encode(host, uts46=True).decode('ascii')
    except Exception:
        return False


def _percent_encode(part: str) -> str:
    """BR-598 (plan auth-space v2 D2): a path or a query of a login link as RFC 3986 writes it: a percent-encoded byte
    already in it kept as written; every other character a path or a query may not carry (a space, a letter that is
    not ASCII, `"<>\\^`{|}[]`, a '%' that starts no encoded byte) as its UTF-8 bytes in upper-case %XX"""
    out, start = [], 0
    for m in _PERCENT_BYTE_RE.finditer(part):
        out.append(urllib.parse.quote(part[start:m.start()], safe=_URL_SAFE))
        out.append(m.group())
        start = m.end()
    out.append(urllib.parse.quote(part[start:], safe=_URL_SAFE))
    return ''.join(out)


def parse_login(url: str) -> LoginRequest:
    """the login link's own URL (PaymentIdentifier.lnurl of a LNURLAUTH: https, or http for an onion host) checked and
    rebuilt (plan v2 D3); raises LoginLinkError for anything that cannot be used.
    BR-598 (plan auth-space v2): the link's ends stripped of C0 controls and space, then no control, format or surrogate
    character anywhere in it (D1); its path and query percent-encoded (D2) — that URL is checked, signed for and sent"""
    if not isinstance(url, str):
        raise LoginLinkError('not a text')
    url = url.strip(_LINK_ENDS)
    if any(unicodedata.category(c) in _HIDDEN_CATEGORIES for c in url):
        raise LoginLinkError('hidden character')
    try:
        u = urllib.parse.urlsplit(url)
        port = u.port  # ValueError on a bad port
        hostname = u.hostname
    except ValueError as e:
        raise LoginLinkError('bad URL') from e
    if '@' in u.netloc:
        raise LoginLinkError('userinfo')
    if not hostname:
        raise LoginLinkError('no host')
    host = hostname[:-1] if hostname.endswith('.') else hostname
    if not _idna_forms_agree(host):
        raise LoginLinkError('IDNA forms differ')
    domain = ascii_host(hostname)
    if not domain or not domain.isascii():
        raise LoginLinkError('host not ASCII')
    netloc = domain if port is None else f'{domain}:{port}'
    query = _percent_encode(u.query)
    rebuilt = urllib.parse.urlunsplit((u.scheme.lower(), netloc, _percent_encode(u.path), query, ''))
    if not is_openable_url(rebuilt):
        raise LoginLinkError('not an openable https/onion URL')
    params = urllib.parse.parse_qsl(query, keep_blank_values=True)
    k1s = [v for k, v in params if k == 'k1']
    if len(k1s) != 1:
        raise LoginLinkError('k1 missing or repeated')
    k1 = k1s[0]
    if len(k1) != 64 or any(c not in '0123456789abcdefABCDEF' for c in k1):
        raise LoginLinkError('k1 is not 32 bytes in hex')
    actions = [v for k, v in params if k == 'action']
    action = actions[0] if len(actions) == 1 and actions[0] in LOGIN_ACTIONS else 'login'
    return LoginRequest(url=rebuilt, domain=domain, k1=bytes.fromhex(k1), action=action)


def _single_bip32_keystore(wallet) -> Optional[BIP32_KeyStore]:
    from .wallet import Standard_Wallet
    if not isinstance(wallet, Standard_Wallet):
        return None
    ks = wallet.keystore
    return ks if isinstance(ks, BIP32_KeyStore) else None


def can_log_in(wallet) -> bool:
    """plan v2 D2 (lnurl-auth): a single-signature wallet that keeps Electrum seed words (2.0 or later); BR-599 (plan
    bip39-auth v2 D4): or one without words that keeps its private keys and a login node. Read without the password"""
    ks = _single_bip32_keystore(wallet)
    if ks is None:
        return False
    if ks.has_seed():
        return ks.get_seed_type() in LOGIN_SEED_TYPES
    return ks.xprv is not None and bool(ks.lud05_xprv)


def can_enable_login(wallet) -> bool:
    """BR-599 (plan v2 D4): a single-signature wallet without words, with its private keys and no login node, whose root
    is known (fingerprint, derivation prefix) and whose account is not below m/138' — the BIP39 words can be checked
    against its account key (an xprv import of a root or a depth-1 node has that shape too)"""
    ks = _single_bip32_keystore(wallet)
    return ks is not None and ks.can_store_login_node()


def linking_path(hashing_privkey: bytes, domain: str) -> Tuple[int, int, int, int]:
    """LUD-05: the first 16 bytes of HMAC-SHA256(hashingKey, domain) as four big-endian uint32"""
    h = hmac.new(hashing_privkey, domain.encode('ascii'), hashlib.sha256).digest()
    return tuple(int.from_bytes(h[i:i + 4], 'big') for i in range(0, 16, 4))


def sign_login(keystore, password: Optional[str], req: LoginRequest) -> Tuple[str, str]:
    """(sig, key) in hex for `req`: the DER signature of k1 by the domain's linkingKey, and its compressed public key.
    Every secret here is a local of this call (plan v2 D1). The branch m/138' comes from the Electrum seed words when
    the wallet keeps them, else from its stored login node (BR-599 D3, D4)"""
    if keystore.has_seed():
        seed = keystore.get_seed(password)
        if calc_seed_type(seed) not in LOGIN_SEED_TYPES:
            raise LoginRefused()
        root = BIP32Node.from_rootseed(
            Mnemonic.mnemonic_to_seed(seed, passphrase=keystore.get_passphrase(password)), xtype='standard')
        own = root.subkey_at_private_derivation(keystore.get_derivation_prefix())
        if own.eckey.get_public_key_bytes(compressed=True) != \
                keystore.get_bip32_node_for_xpub().eckey.get_public_key_bytes(compressed=True):
            raise LoginRefused()
        branch = root.subkey_at_private_derivation([LUD05_PURPOSE])
    elif getattr(keystore, 'lud05_xprv', None):
        try:
            branch = keystore.get_login_node(password)
        except LoginNodeMismatch:
            raise LoginRefused()
    else:
        raise LoginRefused()
    hashing = branch.subkey_at_private_derivation([0])
    path = linking_path(hashing.eckey.get_secret_bytes(), req.domain)
    linking = branch.subkey_at_private_derivation(list(path))  # ints: an index >= 2**31 is hardened
    sig = linking.eckey.ecdsa_sign(req.k1, sigencode=ecc.ecdsa_der_sig_from_r_and_s)
    return sig.hex(), linking.eckey.get_public_key_bytes(compressed=True).hex()


def enable_login(wallet, words: str, passphrase: str, password: Optional[str]) -> None:
    """BR-599 (plan v2 D2b): the one-time «Enable login on sites» of a wallet restored from BIP39 words before 1.3.0. The
    order: the shape (else LoginRefused) -> the wallet password (InvalidPassword) -> the BIP39 root from the words and
    the passphrase -> the check against the account key (else LoginWordsMismatch, nothing written) -> the node encoded
    as the xprv is -> written (else LoginNotSaved, the wallet as it was) -> only then kept in memory. Neither the words
    nor the passphrase are kept anywhere"""
    if not can_enable_login(wallet):
        raise LoginRefused()
    wallet.check_password(password)
    ks = wallet.keystore
    root = BIP32Node.from_rootseed(bip39_to_seed(words, passphrase=passphrase), xtype='standard')
    try:
        enc = ks.encode_login_node(root, password if wallet.has_keystore_encryption() else None)
    except LoginNodeMismatch:
        _logger.info('login: words do not match')
        raise LoginWordsMismatch()
    del root
    d = ks.dump()
    d['lud05_xprv'] = enc
    try:
        wallet.db.put('keystore', d)
        wallet.save_db()
    except Exception as e:
        _logger.info(f'login: node not saved ({type(e).__name__})')
        try:
            wallet.db.put('keystore', ks.dump())
        except Exception:
            pass
        raise LoginNotSaved() from e
    ks.lud05_xprv = enc
    _logger.info('login: enabled')


def words_message(words: str) -> str:
    """BR-599 (plan v2 D6): what the words entry says under the field — the restore's own messages (wizard.validate_seed,
    variant bip39); the words are accepted whatever it says, the account key decides"""
    if not words.strip():
        return ''
    is_checksum, is_wordlist = bip39_is_checksum_valid(words)
    return ('' if is_checksum else _('BIP39 checksum failed')) if is_wordlist else _('Unknown BIP39 wordlist')


def signed_url(req: LoginRequest, sig: str, key: str) -> str:
    """LUD-04 step 3: the URL with its own query, then `sig` and `key`"""
    u = urllib.parse.urlsplit(req.url)
    extra = urllib.parse.urlencode([('sig', sig), ('key', key)])
    return urllib.parse.urlunsplit(u._replace(query=f'{u.query}&{extra}' if u.query else extra))


class LoginAnswer:
    OK = 'ok'
    ERROR = 'error'            # the server's ERROR: the second value is LNURLServerError's sentence
    UNREADABLE = 'unreadable'  # E3
    NO_ANSWER = 'no answer'    # E2
    NOT_SENT = 'not sent'      # BR-797: nothing listens at the proxy of the network settings (Tor is not running)


async def _read_answer(content) -> bytes:
    """the whole body, or the first MAX_ANSWER_BYTES + 1 bytes of a longer one (enough to tell it is too long).
    aiohttp's `read(n)` returns what has arrived so far, at most n bytes — not n bytes — so an answer that comes in
    pieces (two writes of the server, chunks, a proxy) is read piece by piece until the end (b'')"""
    parts, size = [], 0
    while size <= MAX_ANSWER_BYTES:
        part = await content.read(MAX_ANSWER_BYTES + 1 - size)
        if not part:
            break
        parts.append(part)
        size += len(part)
    return b''.join(parts)


async def request_login(url: str) -> Tuple[str, Optional[str]]:
    """ONE GET of the signed URL; (LoginAnswer.*, reason). The body is read whatever the HTTP status (LUD-01), to its
    end, up to MAX_ANSWER_BYTES (a longer one: E3) — except a status of 300-399: no redirect is followed and its body is
    not read, it is an answer the wallet does not understand (E3; BR-589, plan lnurl-safety v2 D2a). No exception
    leaves this coroutine and none of its texts is logged (they carry the URL)"""
    async def on_finish(resp):
        return await _read_answer(resp.content)
    attempts = 0

    async def count_attempts(req, handler):
        # aiohttp itself sends a GET once more when its connection was dropped: the first one may have reached the site
        nonlocal attempts
        attempts += 1
        return await handler(req)
    try:
        body = await Network.async_send_http_on_proxy('get', url, timeout=LOGIN_TIMEOUT, on_finish=on_finish,
                                                      allow_redirects=False, middlewares=(count_attempts,))
    except HttpRedirectNotFollowed:
        _logger.info('login: answer unreadable (redirect)')
        return LoginAnswer.UNREADABLE, None
    except (asyncio.TimeoutError, aiohttp.client_exceptions.ClientError) as e:
        if isinstance(e.__cause__, ProxyConnectionError) and attempts <= 1:  # (the cause: util.make_aiohttp_session)
            _logger.info('login: not sent (the proxy refuses the connection)')
            return LoginAnswer.NOT_SENT, None
        _logger.info(f'login: no answer ({type(e).__name__})')
        return LoginAnswer.NO_ANSWER, None
    except Exception as e:  # check-2 E7: anything else is an answer the wallet cannot read
        _logger.info(f'login: answer unreadable ({type(e).__name__})')
        return LoginAnswer.UNREADABLE, None
    try:
        if len(body) > MAX_ANSWER_BYTES:
            _logger.info('login: answer unreadable (too long)')
            return LoginAnswer.UNREADABLE, None
        text = body.decode('utf-8', errors='replace') if isinstance(body, (bytes, bytearray)) else str(body)
        answer = json.loads(text)
        _raise_on_error_status(answer)
        status = answer.get('status')
        if isinstance(status, str) and status.strip().upper() == 'OK':
            _logger.info('login: answer ok')
            return LoginAnswer.OK, None
    except LNURLServerError as e:
        _logger.info('login: answer error')
        return LoginAnswer.ERROR, str(e)  # «The LNURL server answered with an error:» + the server's words, made safe
    except Exception as e:
        _logger.info(f'login: answer unreadable ({type(e).__name__})')
        return LoginAnswer.UNREADABLE, None
    _logger.info('login: answer unreadable')
    return LoginAnswer.UNREADABLE, None


def no_answer_text(domain: str) -> str:
    return _('No answer from {}. The wallet cannot tell whether the login went through.').format(domain)


def unreadable_text(domain: str) -> str:
    return _('{} gave an answer the wallet does not understand.').format(domain)


def cannot_log_in_text() -> str:
    # BR-599 (check-2 N-R6): names the kinds that cannot; promises nothing about every BIP39 wallet
    return _('This wallet cannot log in to sites. Hardware, watch-only, multisig and imported-key wallets cannot log in, '
             'nor can some wallets made by old versions of Electrum.')


def no_login_key_text() -> str:
    return _('This wallet keeps no seed words, so it cannot log in to sites yet. If it was restored from BIP39 seed '
             'words, enter them once to turn logging in on.')


def words_mismatch_text() -> str:
    return _("These words and passphrase do not make this wallet's keys. Nothing was saved.")


def not_saved_text() -> str:
    return _('The wallet could not save the login key. Nothing was changed.')


def bad_link_text() -> str:
    return _('This login link is damaged or incomplete, so the wallet cannot use it.')


def nothing_sent_text(domain: str) -> str:
    return _('The wallet could not log in. Nothing was sent to {}.').format(domain)


def seed_mismatch_text() -> str:
    return _("This wallet's seed words do not match its keys, so it cannot log in to sites.")
