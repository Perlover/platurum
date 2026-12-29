"""Module for lnurl-related functionality."""
# https://github.com/sipa/bech32/tree/master/ref/python
# https://github.com/lnbits/lnurl

import asyncio
import base64
import binascii
import ipaddress
import json
from typing import Callable, Optional, NamedTuple, Any, TYPE_CHECKING
import re
import unicodedata
import urllib.parse

import aiohttp.client_exceptions
from aiohttp_socks import ProxyConnectionError

from electrum import segwit_addr, util
from electrum.segwit_addr import bech32_decode, Encoding, convertbits, bech32_encode
from electrum.bolt11 import BOLT11DecodeException, BOLT11EncodeException
from electrum.network import Network, HttpRedirectNotFollowed
from electrum.logging import get_logger
from electrum.i18n import _


_logger = get_logger(__name__)


SUPPORTED_LNURL_SCHEMES = ('lnurlp', 'lnurlw')
# Platurum (BR-566, plan pay-parse v1 D3.3 + check E8): the LUD-17 scheme of LNURL-auth, recognised by the parse under
# its own name: SUPPORTED_LNURL_SCHEMES also makes the Android link set (qeapp.LINK_SCHEMES), which keyauth joins with
# the login itself (BR-567)
LNURL_AUTH_SCHEME = 'keyauth'


class LNURLError(Exception): pass

class LNURLCallbackNotSecure(LNURLError):
    """Platurum (BR-720): the address the service gave for the next request is neither https nor .onion; `host` is its host
    ('' without one)"""
    def __init__(self, message: str, *, host: str):
        self.host = host
        super().__init__(message)


class LNURLRequestMayHaveArrived(LNURLError):
    """Platurum (BR-797): a request came to nothing at a second attempt: the first one was sent before its connection was lost, so the
    service may have it, whatever the cause of this exception says"""


def is_proxy_refusal(e: BaseException) -> bool:
    """Platurum (BR-720): `e`, an LNURLError of a request, says that nothing listens at the proxy of the network settings
    (Tor is not running). Not: a proxy that answered and could not reach the host, or that hangs."""
    return e.__cause__ is not None and isinstance(e.__cause__.__cause__, ProxyConnectionError)  # see make_aiohttp_session


class UntrustedLNURLError(LNURLError):
    def __init__(self, message=""):
        # use if error messages are returned by the LNURL server,
        # some services could try to trick users into doing something
        # by sending a malicious error message
        if message:
            message = (
                f"{_('[DO NOT TRUST THIS MESSAGE]:')}\n"
                f"{util.error_text_str_to_safe_str(message)}"
            )
        super().__init__(message)


def safe_server_reason(reason) -> Optional[str]:
    """Platurum (BR-271): the `reason` an LNURL server sent, made safe to show by Electrum's own filter of untrusted
    text (util.error_text_str_to_safe_str: ASCII only, quoted, truncated); None when the server gave no reason as text.
    Every run of whitespace (spaces, newlines, tabs) becomes one space first, so that a long run of spaces cannot push
    words of the server to the start of a line of their own in the dialog, looking like a line of ours"""
    if not isinstance(reason, str) or not reason.strip():
        return None
    return util.error_text_str_to_safe_str(' '.join(reason.split()))


class LNURLServerError(UntrustedLNURLError):
    """Platurum (BR-271): the server answered with an error status (LUD-06: {"status": "ERROR", "reason": ...}).
    `reason` is the server's text as safe_server_reason shows it (None without one); the message gives it as the
    server's words in a sentence of ours, instead of the bare «[DO NOT TRUST THIS MESSAGE]» prefix."""
    def __init__(self, reason):
        self.reason = safe_server_reason(reason)
        LNURLError.__init__(
            self, _('The LNURL server answered with an error:') + '\n' + (self.reason or '<missing reason>'))


def _raise_on_error_status(response) -> None:
    """Platurum (BR-271): the error status of both steps (the first request and the callback) in any letter case —
    a server that writes "Error" means what LUD-06 writes "ERROR"; its answer is never read as a success.
    An answer that is not a JSON object (a list, a string, null, a number) is refused as an invalid response, as a
    text that is not JSON is, instead of Python's «'list' object has no attribute 'get'» further on"""
    if not isinstance(response, dict):
        # (the cause: payment_identifier._lnurl_failure tells by it that there was an answer)
        raise LNURLError("Invalid response from LNURL server") from TypeError(f"not an object: {type(response).__name__}")
    status = response.get("status")
    if isinstance(status, str) and status.strip().upper() == "ERROR":
        raise LNURLServerError(response.get('reason'))


def decode_lnurl(lnurl: str) -> str:
    """Converts bech32 encoded lnurl to url."""
    decoded_bech32 = bech32_decode(
        lnurl, ignore_long_length=True
    )
    hrp = decoded_bech32.hrp
    data = decoded_bech32.data
    if decoded_bech32.encoding is None:
        raise BOLT11DecodeException("Bad bech32 checksum")
    if decoded_bech32.encoding != Encoding.BECH32:
        raise BOLT11DecodeException("Bad bech32 encoding: must be using vanilla BECH32")
    if not hrp.startswith("lnurl"):
        raise BOLT11DecodeException("Does not start with lnurl")
    data = convertbits(data, 5, 8, False)
    url = bytes(data).decode("utf-8")
    return url


def encode_lnurl(url: str) -> str:
    """Encode url to bech32 lnurl string."""
    try:
        url = url.encode("utf-8")
    except UnicodeError as e:
        raise BOLT11EncodeException("invalid url") from e
    bech32_data = convertbits(url, 8, 5, True)
    assert bech32_data
    lnurl = bech32_encode(
        encoding=segwit_addr.Encoding.BECH32, hrp="lnurl", data=bech32_data)
    return lnurl.upper()


def _is_url_safe_enough_for_lnurl(url: str) -> bool:
    # Platurum: the one-argument form of the base is kept (its callers and the tests' stand-ins take a URL); upstream
    # 4.9.0 split it into (scheme, host) for its middleware below
    u = urllib.parse.urlparse(url)
    if u.scheme.lower() == "https":
        return True
    if u.netloc.endswith(".onion"):
        return True
    return False


async def _reject_unsafe_lnurl_urls(
        req: aiohttp.ClientRequest,
        handler: aiohttp.ClientHandlerType,
) -> aiohttp.ClientResponse:
    # aiohttp runs this for every request it sends, including each redirect hop. Platurum: not passed — its requests
    # follow no redirect in aiohttp (BR-589: _request_lnurl checks each hop itself, the callback follows none)
    if not _is_url_safe_enough_for_lnurl(str(req.url)):
        raise LNURLError(f"This lnurl looks unsafe. It must use 'https://' or '.onion' (found: {str(req.url)[:10]}...)")
    return await handler(req)


def _parse_lnurl_response_callback_url(lnurl_response: dict) -> str:
    try:
        callback_url = lnurl_response['callback']
    except KeyError as e:
        raise LNURLError(f"Missing 'callback' field in lnurl response.") from e
    if not _is_url_safe_enough_for_lnurl(callback_url):
        raise LNURLCallbackNotSecure(
            f"This lnurl callback_url looks unsafe. It must use 'https://' or '.onion' (found: {callback_url[:10]}...)",
            host=host_for_text(host_of_url(callback_url)))
    return callback_url


# payRequest
# https://github.com/lnurl/luds/blob/227f850b701e9ba893c080103c683273e2feb521/06.md
class LNURL6Data(NamedTuple):
    callback_url: str
    max_sendable_sat: int
    min_sendable_sat: int
    metadata_plaintext: str
    comment_allowed: int
    #tag: str = "payRequest"

    def __repr__(self):  # Platurum (BR-696): it goes to the log: not the service's text, nor its full callback url
        return (f"LNURL6Data({ascii_host(host_of_url(self.callback_url))}, "
                f"min_sendable_sat={self.min_sendable_sat}, max_sendable_sat={self.max_sendable_sat})")

# withdrawRequest
# https://github.com/lnurl/luds/blob/227f850b701e9ba893c080103c683273e2feb521/03.md
class LNURL3Data(NamedTuple):
    # The URL which LN SERVICE would accept a withdrawal Lightning invoice as query parameter
    callback_url: str
    # Random or non-random string to identify the user's LN WALLET when using the callback URL
    k1: str
    # A default withdrawal invoice description
    default_description: str
    # Min amount the user can withdraw from LN SERVICE, or 0
    min_withdrawable_sat: int
    # Max amount the user can withdraw from LN SERVICE,
    # or equal to minWithdrawable if the user has no choice over the amounts
    max_withdrawable_sat: int

    def __repr__(self):
        return (  # don't log secrets (k1 + full callback url); Platurum (BR-696): nor the service's text
            f"LNURL3Data({ascii_host(host_of_url(self.callback_url))}, "
            f"min_withdrawable_sat={self.min_withdrawable_sat}, "
            f"max_withdrawable_sat={self.max_withdrawable_sat})"
        )

LNURLData = LNURL6Data | LNURL3Data


# Platurum (BR-589, plan lnurl-safety v2 D2b): the redirects the first request of an LNURL follows — the statuses aiohttp
# itself follows, at most MAX_LNURL_REDIRECTS hops (4 requests): a custom domain -> its provider is one hop, a short URL
# -> the service -> its canonical path two, one spare; each hop is a host the person never saw
_FOLLOWED_REDIRECTS = (301, 302, 303, 307, 308)
MAX_LNURL_REDIRECTS = 3


def _redirect_target(url: str, status: int, location: Optional[str]) -> Optional[str]:
    """Platurum (BR-589, plan v2 D2b + check-2 N9): the URL a redirect of the first request leads to, or None when it is
    not followed: a status aiohttp would not follow; no Location; a Location with whitespace, control or non-ASCII
    characters (a URI reference has none); a target without a host or with a port that does not parse, or that is no web
    address; a target the LNURL gate refuses (https, or a .onion host). A relative or scheme-less Location is resolved
    against `url`, the URL of the request that got the redirect"""
    if status not in _FOLLOWED_REDIRECTS or not isinstance(location, str) or not location:
        return None
    if any(not ('!' <= c <= '~') for c in location):
        return None
    try:
        target = urllib.parse.urljoin(url, location)
        u = urllib.parse.urlsplit(target)
        u.port  # raises ValueError on a bad port
        # (BR-797: the gate lets any scheme of a .onion host pass)
        if not u.hostname or u.scheme not in ('http', 'https') or not _is_url_safe_enough_for_lnurl(target):
            return None
    except ValueError:
        return None
    return target


async def _request_lnurl(url: str) -> dict:
    """Requests payment data from a lnurl. Platurum (BR-589, plan v2 D2b): aiohttp follows no redirect here; a redirect
    is followed hop by hop, each target checked by _redirect_target before it is asked, at most MAX_LNURL_REDIRECTS hops;
    a redirect not followed is an invalid response (the LNURLError is raised from the HttpRedirectNotFollowed of the last
    answer). The log names the status and the hop only, never a URL"""
    if not _is_url_safe_enough_for_lnurl(url):
        raise LNURLError(f"This lnurl looks unsafe. It must use 'https://' or '.onion' (found: {url[:10]}...)")
    hop = 0
    while True:
        try:
            response_raw = await Network.async_send_http_on_proxy("get", url, timeout=10, allow_redirects=False)
            break
        except HttpRedirectNotFollowed as e:
            target = _redirect_target(url, e.status, e.location) if hop < MAX_LNURL_REDIRECTS else None
            _logger.info(f"redirect {e.status} at hop {hop}: {'followed' if target else 'refused'}")
            if target is None:
                raise LNURLError("Invalid response from LNURL server") from e
            url = target
            hop += 1
        except asyncio.TimeoutError as e:
            raise LNURLError("LNURL server did not reply in time.") from e
        except aiohttp.client_exceptions.ClientResponseError as e:  # str(e) contains the url
            # upstream #11384/#11395: the status only; Platurum (BR-249): raised from it, try_resolve_lnurlpay reads
            # the status of __cause__
            raise LNURLError(f"LNURL server returned HTTP status {e.status}") from e
        except (aiohttp.client_exceptions.InvalidURL, aiohttp.client_exceptions.NonHttpUrlClientError):  # str(e) is the url
            raise LNURLError("Invalid LNURL url")
        except aiohttp.client_exceptions.ClientError as e:
            raise LNURLError(f"Client error: {e}") from e
    try:
        response = json.loads(response_raw)
    except (json.JSONDecodeError, UnicodeDecodeError):  # upstream #11396: the body comes as bytes
        raise LNURLError(f"Invalid response from LNURL server")

    _raise_on_error_status(response)
    return response


def _parse_lnurl6_response(lnurl_response: dict) -> LNURL6Data:
    # parse lnurl6 "metadata"
    metadata_plaintext = ""
    try:
        metadata_raw = lnurl_response["metadata"]
        metadata = json.loads(metadata_raw)
        for m in metadata:
            if m[0] == 'text/plain':
                metadata_plaintext = str(m[1])
    except Exception as e:
        raise LNURLError(
            f"Missing or malformed 'metadata' field in lnurl6 response. exc: {e!r}") from e
    # parse lnurl6 "callback"
    callback_url = _parse_lnurl_response_callback_url(lnurl_response)
    # parse lnurl6 "minSendable"/"maxSendable"
    try:
        max_sendable_sat = int(lnurl_response['maxSendable']) // 1000
        min_sendable_sat = int(lnurl_response['minSendable']) // 1000
    except Exception as e:
        raise LNURLError(
            f"Missing or malformed 'minSendable'/'maxSendable' field in lnurl6 response. {e=!r}") from e
    # parse lnurl6 "commentAllowed" (optional, described in lnurl-12)
    try:
        comment_allowed = int(lnurl_response['commentAllowed']) if 'commentAllowed' in lnurl_response else 0
    except Exception as e:
        raise LNURLError(f"Malformed 'commentAllowed' field in lnurl6 response. {e=!r}") from e
    data = LNURL6Data(
        callback_url=callback_url,
        max_sendable_sat=max_sendable_sat,
        min_sendable_sat=min_sendable_sat,
        metadata_plaintext=metadata_plaintext,
        comment_allowed=comment_allowed,
    )
    return data


def _parse_lnurl3_response(lnurl_response: dict) -> LNURL3Data:
    """Parses the server response received when requesting a LNURL-withdraw (lud3) request"""
    callback_url = _parse_lnurl_response_callback_url(lnurl_response)
    if not (k1 := lnurl_response.get('k1')):
        raise UntrustedLNURLError("Missing k1 value in LNURL3 response")  # Platurum (BR-696): not the reply: it is logged
    default_description = lnurl_response.get('defaultDescription', '')
    try:
        min_withdrawable_sat = int(lnurl_response['minWithdrawable'] or 0) // 1000
        max_withdrawable_sat = int(lnurl_response['maxWithdrawable']) // 1000
        assert max_withdrawable_sat >= min_withdrawable_sat, f"Invalid amounts: max < min amount"
        assert max_withdrawable_sat > 0, f"Invalid max amount: {max_withdrawable_sat} sat"
    except Exception as e:
        raise LNURLError(
            f"Missing or malformed 'minWithdrawable'/'minWithdrawable' field in lnurl3 response. {e=!r}") from e
    return LNURL3Data(
        callback_url=callback_url,
        k1=k1,
        default_description=default_description,
        min_withdrawable_sat=min_withdrawable_sat,
        max_withdrawable_sat=max_withdrawable_sat,
    )


async def request_lnurl(url: str) -> LNURLData:
    lnurl_dict = await _request_lnurl(url)
    tag = lnurl_dict.get('tag')
    if tag == 'payRequest':  # only LNURL6 is handled atm
        return _parse_lnurl6_response(lnurl_dict)
    elif tag == 'withdrawRequest':
        return _parse_lnurl3_response(lnurl_dict)
    raise UntrustedLNURLError(f"Unknown subtype of lnurl. tag={tag}")


async def try_resolve_lnurlpay(lnurl: Optional[str], *, server_errors: bool = False) -> Optional[LNURL6Data]:
    """None when the lnurl gives no LNURL-pay answer. `server_errors` (Platurum, BR-249 F2): a server that answers with
    an error — the error status of LUD-06 in any letter case, or an HTTP error status (aiohttp raises for 400 and
    above; the reason is then «HTTP <code>») — raises LNURLServerError instead, for a caller that shows its reason;
    BR-720: a proxy that refuses the connection raises the LNURLError of the request (is_proxy_refusal)"""
    if lnurl:
        try:
            result = await request_lnurl(lnurl)
            assert isinstance(result, LNURL6Data), f"lnurl result is not LNURL-pay response: {result=}"
            return result
        except Exception as request_error:
            if server_errors and (isinstance(request_error, LNURLServerError) or is_proxy_refusal(request_error)):
                raise
            http_error = request_error.__cause__  # _request_lnurl: the LNURLError of a client error is raised from it
            if server_errors and isinstance(http_error, aiohttp.client_exceptions.ClientResponseError):
                raise LNURLServerError(f'HTTP {http_error.status}') from request_error
            # Platurum (BR-589, plan v2 D2b): a redirect not followed is shown as the status of its (last) answer
            if server_errors and isinstance(http_error, HttpRedirectNotFollowed):
                raise LNURLServerError(f'HTTP {http_error.status}') from request_error
            _logger.debug(f"Error resolving lnurl: {request_error!r}")
    return None

async def request_lnurl_withdraw_callback(callback_url: str, k1: str, bolt_11: str) -> None:
    assert bolt_11
    params = {
        "k1": k1,
        "pr": bolt_11,
    }
    await callback_lnurl(
        url=callback_url,
        params=params
    )

async def callback_lnurl(url: str, params: dict) -> dict:
    """Requests an invoice from a lnurl supporting server."""
    if not _is_url_safe_enough_for_lnurl(url):
        raise LNURLError(f"This lnurl looks unsafe. It must use 'https://' or '.onion' (found: {url[:10]}...)")
    attempts = 0

    async def count_attempts(req, handler):
        # Platurum (BR-797): aiohttp itself sends a GET once more when its connection was dropped
        nonlocal attempts
        attempts += 1
        return await handler(req)
    try:
        # Platurum (BR-589, plan v2 D2a): the callback carries the amount or the invoice and k1 — it goes to its URL only,
        # a redirect is not followed and is not an answer
        response_raw = await Network.async_send_http_on_proxy("get", url, params=params, allow_redirects=False,
                                                              middlewares=(count_attempts,))
    except HttpRedirectNotFollowed as e:
        raise LNURLError("Invalid response from LNURL server") from e
    except asyncio.TimeoutError as e:
        raise LNURLError("LNURL server did not reply in time.") from e
    except aiohttp.client_exceptions.ClientResponseError as e:  # str(e) contains the url, with k1 or the invoice
        raise LNURLError(f"LNURL server returned HTTP status {e.status}") from e
    except (aiohttp.client_exceptions.InvalidURL, aiohttp.client_exceptions.NonHttpUrlClientError):  # str(e) is the url
        raise LNURLError("Invalid LNURL url")
    except aiohttp.client_exceptions.ClientError as e:
        raise (LNURLRequestMayHaveArrived if attempts > 1 else LNURLError)(f"Client error: {e}") from e
    except EOFError as e:  # a proxy that hangs up while it is greeted
        if attempts > 1:
            raise LNURLRequestMayHaveArrived(f"Client error: {type(e).__name__}") from e
        raise
    try:
        response = json.loads(response_raw)
        # Platurum (BR-193, plan lnurl-success D1): the reply without the content of `successAction` (its kind and the
        # lengths of its fields only)
        _logger.debug(f"lnurl response: {_describe_callback_response(response)}")
    except (json.JSONDecodeError, UnicodeDecodeError):  # upstream #11396: the body comes as bytes
        raise LNURLError(f"Invalid response from LNURL server")

    _raise_on_error_status(response)
    # Platurum (BR-193, plan lnurl-success D1): LUD-09 `successAction` is no longer refused here (this function also
    # serves LNURL-withdraw, which ignores it); a payment parses it with parse_success_action (PaymentIdentifier
    # ._do_finalize) and refuses before paying only what the app could not show.
    # TODO: handling of specific errors (validate fields, e.g. for lnurl6)
    return response


LN_ADDRESS_RE = re.compile(
    r"[a-zA-Z0-9\-_][a-zA-Z0-9\-_.]*(\+[a-zA-Z0-9\-_.]+)?"          # username
    r"@"
    r"[a-zA-Z0-9\-]+(\.[a-zA-Z0-9\-]+)*"       # domain labels
    r"\.[a-zA-Z]{2,}"                          # tld (alphabetic, so no bare IPv4)
)


def lightning_address_to_url(address: str) -> Optional[str]:
    """Converts an email-type lightning address to a decoded lnurl.
    see https://github.com/fiatjaf/lnurl-rfc/blob/luds/16.md
    """
    if LN_ADDRESS_RE.fullmatch(address):
        username, domain = address.split("@")
        scheme = 'http' if domain.endswith('.onion') else 'https'
        return f"{scheme}://{domain}/.well-known/lnurlp/{username}"


# --- Platurum (BR-193 + BR-194, plan lnurl-success D1/D1'/D3'/D7): LUD-09 / LUD-10 `successAction` ---------------------
# What the service sends with the invoice to be shown AFTER the payment: a message, a link, or a text encrypted with the
# payment's preimage (AES-CBC). Before paying the app refuses only what it could not show (an unknown kind, an aes text
# that cannot be decrypted by construction, a field far beyond the standard); everything else is paid and shown.
# Upstream (spesmilo/electrum#10269) plans its own LUD-09: the conflict points are parse_success_action, the refusal
# removed from callback_lnurl, PaymentIdentifier._do_finalize and the wallet dict 'platurum_lnurl_pay_records'.

SUCCESS_ACTION_TEXT_LIMIT = 4096      # code points of message / description / url (LUD-09: 144)
SUCCESS_ACTION_CIPHER_LIMIT = 8192    # bytes of the decoded ciphertext (LUD-10: 4 KiB; twice that, design §15 p.3)
SUCCESS_ACTION_QR_LIMIT = 600         # UTF-8 bytes of a text that still gets a QR code (design §5)
_SUCCESS_ACTION_FIELDS = ('message', 'description', 'url', 'ciphertext', 'iv')
# the marks of direction removed from the service's words (design §5)
_BIDI_MARKS = frozenset('‎‏‪‫‬‭‮⁦⁧⁨⁩')


class LNURLSuccessActionError(Exception):
    """the reply could not be shown after paying: `reason` is 'unknown' (a kind the app does not know) or 'damaged'"""
    def __init__(self, reason: str):
        assert reason in ('unknown', 'damaged'), reason
        super().__init__(reason)
        self.reason = reason


def _describe_callback_response(response) -> str:
    """the callback's reply for the log: as before, but `successAction` only as its kind and the lengths of its fields"""
    if not isinstance(response, dict):
        return f"<{type(response).__name__}>"
    rest = {k: v for k, v in response.items() if k != 'successAction'}
    if 'successAction' not in response:
        sa = 'absent'
    elif response['successAction'] is None:
        sa = 'null'
    elif isinstance(response['successAction'], dict):
        sa_value = response['successAction']
        tag = sa_value.get('tag')
        kind = tag if isinstance(tag, str) and tag in ('message', 'url', 'aes') else 'other'
        lengths = {k: len(sa_value[k]) for k in _SUCCESS_ACTION_FIELDS if isinstance(sa_value.get(k), str)}
        sa = f"tag={kind} lengths={lengths}"
    else:
        sa = f"<{type(response['successAction']).__name__}>"
    return f"{rest} successAction={sa}"


def _no_lone_surrogates(text: str) -> str:
    """a lone surrogate (valid in JSON, not in UTF-8) becomes U+FFFD (plan v2 D1'): what is stored is what is shown"""
    return ''.join('�' if 0xD800 <= ord(c) <= 0xDFFF else c for c in text)


def _over_limit(value) -> bool:
    return isinstance(value, str) and len(value) > SUCCESS_ACTION_TEXT_LIMIT


def _strict_base64(value) -> bytes:
    """base64 with ASCII whitespace allowed anywhere (wrapped lines), nothing else (plan v2 D1')"""
    if not isinstance(value, str):
        raise LNURLSuccessActionError('damaged')
    compact = value.translate({ord(c): None for c in ' \t\n\r'})
    try:
        return base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError):
        raise LNURLSuccessActionError('damaged') from None


def parse_success_action(success_action) -> Optional[dict]:
    """LUD-09/10 `successAction` of a payRequest callback's reply -> None (nothing to show: absent, null, {}, "", [],
    false, 0, or a message / url that is empty or not a string) or the normalized action, its texts as received (lone
    surrogates replaced), `ciphertext` and `iv` as the canonical base64 of their bytes (whitespace gone):
    {'tag': 'message', 'message'} | {'tag': 'url', 'description', 'url'} | {'tag': 'aes', 'description', 'ciphertext',
    'iv'}; a missing description is ''.
    Raises LNURLSuccessActionError('unknown' | 'damaged')."""
    if not success_action:
        return None
    if not isinstance(success_action, dict):
        raise LNURLSuccessActionError('unknown')
    tag = success_action.get('tag')
    if not isinstance(tag, str) or tag not in ('message', 'url', 'aes'):
        raise LNURLSuccessActionError('unknown')
    fields = {'message': ('message',), 'url': ('description', 'url'), 'aes': ('description',)}[tag]
    if any(_over_limit(success_action.get(k)) for k in fields):
        raise LNURLSuccessActionError('damaged')
    description = success_action.get('description')
    description = _no_lone_surrogates(description) if isinstance(description, str) else ''
    if tag == 'message':
        message = success_action.get('message')
        if not isinstance(message, str) or not message:
            return None
        return {'tag': 'message', 'message': _no_lone_surrogates(message)}
    if tag == 'url':
        url = success_action.get('url')
        if not isinstance(url, str) or not url:
            return None
        return {'tag': 'url', 'description': description, 'url': _no_lone_surrogates(url)}
    # aes (LUD-10)
    ciphertext = _strict_base64(success_action.get('ciphertext'))
    iv = _strict_base64(success_action.get('iv'))
    if len(iv) != 16 or not ciphertext or len(ciphertext) % 16 != 0 or len(ciphertext) > SUCCESS_ACTION_CIPHER_LIMIT:
        raise LNURLSuccessActionError('damaged')
    # stored as the canonical base64 of the decoded bytes, not as sent (review F-A1, coordinator's round-1 decision):
    # whitespace allowed above is not counted by the limits, so the stored size follows the decoded ones only
    return {'tag': 'aes', 'description': description,
            'ciphertext': base64.b64encode(ciphertext).decode('ascii'), 'iv': base64.b64encode(iv).decode('ascii')}


def host_of_url(url: str) -> str:
    try:
        return urllib.parse.urlsplit(url).hostname or ''
    except ValueError:
        return ''


def ascii_host(host: str) -> str:
    """a host name in its ASCII form (lower case, IDNA `xn--...` for a non-ASCII name; as given when that fails)"""
    host = (host or '').strip().rstrip('.').lower()
    if host.isascii():
        return host
    try:
        return host.encode('idna').decode('ascii')
    except UnicodeError:
        return host


def host_for_text(host: str) -> str:
    """`host` (as host_of_url gives it) in its ASCII form, to be named in a sentence of ours; '' when it is no host name or IP
    address: free text of whoever wrote the URL (BR-720). An underscore: such names exist and are looked up"""
    host = ascii_host(host)
    if len(host) <= 253 and _LDH_HOST_RE.fullmatch(host.replace('_', '-')):
        return host
    try:
        return host if '%' not in host and ipaddress.ip_address(host) else ''  # (after «%» any text is a valid zone)
    except ValueError:
        return ''


def service_name(callback_url: str, lnurl_url: Optional[str]) -> str:
    """Platurum (BR-797): the service as a sentence or a window of ours names it: the callback's host; the link's own when that
    is no host name (host_for_text); else «Unknown». Never ''"""
    return host_for_text(host_of_url(callback_url)) or host_for_text(host_of_url(lnurl_url or '')) or _('Unknown')


def lnurl_pay_domain(*, address: Optional[str], lnurl_url: Optional[str]) -> str:
    """the domain the user knows the service by: of the typed Lightning address, else of the LNURL's URL (ASCII)"""
    address = (address or '').strip().lower()
    return ascii_host(address.split('@', 1)[1] if '@' in address else host_of_url(lnurl_url or ''))


def make_lnurl_pay_record(*, address: Optional[str], lnurl_url: Optional[str], callback_url: str,
                          action: Optional[dict]) -> dict:
    """the record of one LNURL payment (plan lnurl-success D3/D3'): the typed Lightning address ('' for a bare LNURL),
    the domain of the reply's header, the callback's host, the parsed action (None: nothing to show)"""
    address = (address or '').strip().lower()
    return {
        'v': 1,
        'address': address,
        'domain': lnurl_pay_domain(address=address, lnurl_url=lnurl_url),
        'callback_host': ascii_host(host_of_url(callback_url)),
        'action': action,
    }


def clean_service_text(text: str) -> str:
    """the service's words for the screen (design §5): line breaks kept (CR LF -> LF), other control characters and the
    marks of direction removed, a lone surrogate -> U+FFFD"""
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    out = []
    for c in text:
        if c == '\n':
            out.append(c)
            continue
        if c in _BIDI_MARKS:
            continue
        cat = unicodedata.category(c)
        if cat == 'Cc':
            continue
        out.append('�' if cat == 'Cs' else c)
    return ''.join(out)


_LDH_HOST_RE = re.compile(r'[a-z0-9-]+(\.[a-z0-9-]+)*')
# the last label of a host a browser reads as an IPv4 address (WHATWG URL, «ends in a number»): all digits, or 0x and
# hex digits — 1.2.3.4, 2130706433, 0x7f000001, 0177.0.0.1
_NUMERIC_LAST_LABEL_RE = re.compile(r'[0-9]+|0x[0-9a-f]*')


def is_openable_url(url: str) -> bool:
    """«Open» is offered (design §7, stricter by plan D7): https, or http to a .onion host; a host name of ASCII letters,
    digits, dashes and dots that is not an IP address in any form (review F-A5: what Qt opens for a numeric host is not
    what the screen names); no userinfo; no whitespace, control, format (bidi, zero width) or surrogate character"""
    if not isinstance(url, str) or not url:
        return False
    for c in url:
        if c.isspace() or unicodedata.category(c) in ('Cc', 'Cf', 'Cs'):
            return False
    try:
        u = urllib.parse.urlsplit(url)
        host = u.hostname
        u.port  # raises ValueError on a bad port
    except ValueError:
        return False
    if not host or '@' in u.netloc or not _LDH_HOST_RE.fullmatch(host):
        return False
    if _NUMERIC_LAST_LABEL_RE.fullmatch(host.rsplit('.', 1)[-1]):
        return False  # an IPv4 address (an IPv6 literal is no LDH host above)
    scheme = u.scheme.lower()
    return scheme == 'https' or (scheme == 'http' and host.endswith('.onion'))


def is_own_host(host: str, own_hosts) -> bool:
    """the host is one of `own_hosts` or a subdomain of one of them (at a dot), all compared in ASCII"""
    host = ascii_host(host)
    if not host:
        return False
    for own in own_hosts:
        own = ascii_host(own)
        if own and (host == own or host.endswith('.' + own)):
            return True
    return False


def success_action_view(record: Optional[dict], preimage: Optional[bytes]) -> dict:
    """what the block shows for a stored record (plan D7): {} when there is nothing to show (no record, no action, an
    empty text, an empty decryption); else kind, domain, description, text, qr (the text fits a QR code), openable +
    url (the link to open), foreignHost (the link's host when it is not the service's), failed + preimage (an aes text
    that could not be decrypted, with the proof of payment when there is one)"""
    if not record or not isinstance(record.get('action'), dict):
        return {}
    action = record['action']
    tag = action.get('tag')
    if tag not in ('message', 'url', 'aes'):
        return {}
    view = dict(kind=tag, domain=record.get('domain') or '',
                description=clean_service_text(action.get('description') or ''),
                text='', qr=True, openable=False, url='', foreignHost='', failed=False, preimage='')
    if tag == 'message':
        view['text'] = clean_service_text(action.get('message') or '')
    elif tag == 'url':
        raw = action.get('url') or ''
        view['text'] = clean_service_text(raw)
        if is_openable_url(raw):
            view['openable'] = True
            view['url'] = raw
        # the host the warning names (review F-A3/F-A4, B-8): of the link AS SHOWN (its invisible marks removed) and
        # only a plain ASCII host name (letters, digits, '-', '.'; IDN as xn--), so nothing else a server wrote — a
        # %N for QML's .arg, a mark of direction — reaches the sentence. Not a plain host even then: no warning (such
        # a link is never openable, line №7 says so)
        host = ascii_host(host_of_url(view['text']))
        if (host and _LDH_HOST_RE.fullmatch(host)
                and not is_own_host(host, (record.get('domain'), record.get('callback_host')))):
            view['foreignHost'] = host
    else:  # aes
        from .crypto import aes_decrypt_with_iv
        try:
            if not preimage:
                raise ValueError('no preimage')
            plain = aes_decrypt_with_iv(preimage, _strict_base64(action.get('iv')),
                                        _strict_base64(action.get('ciphertext')))
            view['text'] = clean_service_text(plain.decode('utf-8'))
        except Exception:
            view['failed'] = True
            view['preimage'] = preimage.hex() if preimage else ''
            return view
    if not view['text'].strip():
        return {}
    view['qr'] = len(view['text'].encode('utf-8')) <= SUCCESS_ACTION_QR_LIMIT
    return view
