import asyncio
import ssl
import time
import urllib
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from enum import IntEnum
from typing import NamedTuple, Optional, Callable, List, TYPE_CHECKING, Tuple, Union

import aiohttp

from . import bitcoin, bolt12, lnurl as lnurl_module
from .contacts import AliasNotFoundException
from .i18n import _
from .invoices import Invoice
from .logging import Logger, get_logger
from .util import parse_max_spend, InvoiceError, format_satoshis_plain
from .util import get_asyncio_loop, log_exceptions, HttpBodyTooLarge
from .transaction import PartialTxOutput, script_GetOp
from .lnurl import (decode_lnurl, request_lnurl, callback_lnurl, LNURLError,
                    lightning_address_to_url, try_resolve_lnurlpay, LNURL6Data,
                    LNURL3Data, LNURLData, SUPPORTED_LNURL_SCHEMES,
                    parse_success_action, LNURLSuccessActionError, lnurl_pay_domain,
                    LNURLServerError, UntrustedLNURLError, safe_server_reason, LNURL_AUTH_SCHEME, host_for_text, host_of_url,
                    LNURLCallbackNotSecure, is_proxy_refusal, LNURLRequestMayHaveArrived)
from .network import HttpRedirectNotFollowed
from .bitcoin import opcodes, construct_script
from .bolt11 import BOLT11InvoiceException
from .lnutil import IncompatibleOrInsaneFeatures
from .bip21 import parse_bip21_URI, InvalidBitcoinURI, LIGHTNING_URI_SCHEME, BITCOIN_BIP21_URI_SCHEME
from .segwit_addr import bech32_decode

if TYPE_CHECKING:
    from .wallet import Abstract_Wallet
    from .transaction import Transaction
    from .simple_config import SimpleConfig


def maybe_extract_bech32_lightning_payment_identifier(data: str) -> Optional[str]:
    data = remove_uri_prefix(data, prefix=LIGHTNING_URI_SCHEME)
    if not data.startswith('ln'):
        return None
    if bolt12.is_offer(data):
        return data
    decoded_bech32 = bech32_decode(data, ignore_long_length=True)
    if not decoded_bech32.hrp or not decoded_bech32.data:
        return None
    return data


def read_bolt12_offer(text: str) -> Tuple[Optional['bolt12.BOLT12Offer'], Optional[str]]:
    """Platurum (BR-616, plan v2 Р2): (the offer, None) for an offer this wallet can pay, or (None, the sentence that
    says why not) — it cannot be read, it is for another network, its price is in a currency (any `offer_currency`,
    'BTC' included: ISO 4217 has no BTC, so the unit of its amount is unknown), or it has expired. Nothing is sent."""
    try:
        offer = bolt12.BOLT12Offer.decode(text)
    except bolt12.NoMatchingChainError:
        return None, _('This offer is for another Bitcoin network than this wallet.')
    except Exception as e:
        get_logger(__name__).debug(f'unreadable bolt12 offer: {type(e).__name__}')
        return None, _('This offer is damaged and cannot be read.')
    if offer.offer_currency is not None:
        return None, _('The app cannot pay this offer: its price is set in a currency, not as an amount of bitcoin.')
    if offer.is_expired:
        return None, _('This offer has expired.')
    return offer, None


def _lnurl_failure(e: LNURLError) -> Tuple[Optional[str], Optional[int]]:
    """Platurum (BR-716): what went wrong with a request to an LNURL server, read from the exception lnurl.py raised `e`
    from: ('status', the HTTP status) an error status or a redirect that is not followed; ('proxy', None) the proxy of the
    network settings refuses the connection; ('unreachable', None) no
    connection — any other failure of the proxy included (util.make_aiohttp_session raises it as a bare ClientError), and a
    certificate that is refused (through a proxy it comes as a ClientOSError from the ssl error); ('no_answer',
    None) a timeout or a connection lost on the way, also when a second attempt then failed otherwise; ('bad_answer', None)
    an answer that is not a JSON object, that is too long, without a field LNURL asks for, or with an unknown tag;
    (None, None): `e` does not say"""
    cause = e.__cause__
    if isinstance(cause, (aiohttp.ClientResponseError, HttpRedirectNotFollowed)):
        return 'status', cause.status
    if isinstance(cause, HttpBodyTooLarge):
        return 'bad_answer', None
    if isinstance(e, LNURLRequestMayHaveArrived):  # (BR-797) before the cause: «could not connect» would be untrue
        return 'no_answer', None
    if is_proxy_refusal(e):
        return 'proxy', None
    if (isinstance(cause, aiohttp.ClientConnectorError) or type(cause) is aiohttp.ClientError
            or cause is not None and isinstance(cause.__cause__, ssl.SSLError)):
        return 'unreachable', None
    if isinstance(cause, (asyncio.TimeoutError, aiohttp.ClientError)):
        return 'no_answer', None
    if (cause is not None or isinstance(e, UntrustedLNURLError)
            or isinstance(e.__context__, (ValueError, aiohttp.NonHttpUrlClientError))):
        # (ValueError: of json, of the bytes that are no text, or of a callback that is no address)
        return 'bad_answer', None
    return None, None


def _lnurl_request_error(e: LNURLError, host: str) -> Optional[str]:
    """Platurum (BR-716, BR-797): a request to the LNURL service `host` came to nothing, in our words; None: `e` does not say"""
    kind, status = _lnurl_failure(e)
    if kind == 'proxy':
        return _proxy_refusal_text()
    if kind == 'status':
        return _('The LNURL server answered with an error:') + f'\nHTTP {status}'
    if kind == 'unreachable':
        # after a redirect it is another host than the link's: aiohttp names the one that is not there
        return _('Could not connect: {}').format(host_for_text(getattr(e.__cause__, 'host', None)) or host)
    if kind == 'no_answer':
        return _('{} did not answer. Try again later.', context='ChannelBackup').format(host)
    if kind == 'bad_answer':
        return _bad_answer_text(host)
    return None


def withdrawal_request_error(e: BaseException, *, callback_url: str, service: str) -> str:
    """Platurum (BR-797): the second request of a withdrawal (lnurl.request_lnurl_withdraw_callback) came to nothing: what the
    person reads, as of the first request. `service`: lnurl.service_name. The caller logs the cause"""
    if isinstance(e, LNURLServerError):
        return str(e)
    if not host_for_text(host_of_url(callback_url)) and not is_proxy_refusal(e):
        return _bad_answer_text(service)  # `service` is another host then: it did answer, with an address that is none
    if isinstance(e, LNURLError):
        return _lnurl_request_error(e, service) or str(e)
    # what lnurl.py lets through as it came, as in PaymentIdentifier._do_resolve
    if isinstance(e, (EOFError, UnicodeError)):
        return _('Could not connect: {}').format(service)
    if isinstance(e, (TypeError, AttributeError, ValueError, RecursionError)):
        return _bad_answer_text(service)
    return str(e) or _('Unknown error')


def _bad_answer_text(host: str) -> str:
    return _('{} gave an answer the wallet does not understand.').format(host)


def _damaged_link_text() -> str:
    return _('The address inside this link is damaged.')


def _proxy_refusal_text() -> str:
    return _('The proxy from the network settings does not answer, so the wallet could not connect. If you use Tor, check '
             'that it is running.')


def remove_uri_prefix(data: str, *, prefix: str) -> str:
    assert isinstance(data, str) and isinstance(prefix, str)
    data = data.lower().strip()
    data = data.removeprefix(prefix + ':')
    return data


def maybe_extract_url_from_lud_17_uri(data: str) -> Optional[str]:
    """https://github.com/lnurl/luds/blob/luds/17.md"""
    link = lud_17_link(data)
    return link[1] if link and link[0] in SUPPORTED_LNURL_SCHEMES else None


def lud_17_link(data: str) -> Optional[Tuple[str, str]]:
    """Platurum (BR-566, plan pay-parse v1 D3.3 + check E4): (scheme, URL) of a LUD-17 link — `lnurlp://` and
    `lnurlw://` with a path (as Electrum), `keyauth://` with or without one (LUD-04's own login URL has none); the URL
    with `https` in place of the scheme (`http` for an onion host). None for anything else."""
    data = data.strip()
    try:
        parsed = urllib.parse.urlsplit(data)
    except ValueError:
        return None
    if parsed.scheme not in SUPPORTED_LNURL_SCHEMES + (LNURL_AUTH_SCHEME,):
        return None
    if not (host := parsed.hostname):
        return None
    if not parsed.path and parsed.scheme != LNURL_AUTH_SCHEME:
        return None
    is_onion = host.endswith('.onion')
    url_scheme = 'http' if is_onion else 'https'
    return parsed.scheme, urllib.parse.urlunsplit(parsed._replace(scheme=url_scheme))


def _url_tags(url: str) -> List[str]:
    """Platurum (BR-584, plan lnurl-safety v2 D3 + check E3): the values of every query parameter of `url` named exactly
    `tag`, in order; [] for a URL that cannot be split"""
    try:
        query = urllib.parse.urlsplit(url).query
    except ValueError:
        return []
    return [v for k, v in urllib.parse.parse_qsl(query, keep_blank_values=True) if k == 'tag']


def is_lnurl_auth_url(url: str) -> bool:
    """Platurum (BR-566, D3.2 + check E10): the LNURL's URL carries the query parameter `tag` equal to `login`
    (LUD-04: no GET is made for it). Any other `tag` (e.g. LUD-08's `withdrawRequest`) is not a login."""
    return 'login' in _url_tags(url)


# Platurum (BR-584, plan lnurl-safety v2 D3): the kinds a LUD-08 URL may name in its own `tag`, and the expectation of a
# URL that names both of them — no answer matches it
_LNURL_KINDS = ('payRequest', 'withdrawRequest')
_LNURL_KINDS_CONFLICT = 'conflicting tags'


def lnurl_kind_named(url: str) -> Optional[str]:
    """Platurum (BR-584, plan v2 D3): the kind of request a bech32 LNURL's URL names in `tag` (LUD-08: exact name and
    case) — 'payRequest' or 'withdrawRequest'; _LNURL_KINDS_CONFLICT when it names both; None when it names neither"""
    kinds = {t for t in _url_tags(url) if t in _LNURL_KINDS}
    if len(kinds) > 1:
        return _LNURL_KINDS_CONFLICT
    return kinds.pop() if kinds else None


def lightning_parameters(query: str) -> List[str]:
    """Platurum (BR-566, D3.4/D3.5): the values of every query parameter named `lightning` in any letter case, in
    order (LUD-01's fallback: `?lightning=LNURL1...` inside another URI)"""
    return [v for k, v in urllib.parse.parse_qsl(query, keep_blank_values=True) if k.lower() == LIGHTNING_URI_SCHEME]


def web_link_query(text: str) -> Optional[Tuple[bool, str]]:
    """Platurum (BR-566, D3.5 + check E5): (has_scheme, query) of a web link — `http(s)://` with any host, or a
    scheme-less `host.tld[/path]?query` whose host (the text up to the first `/` or `?`) is wholly a domain name.
    None for anything else (a scheme-less text without `?` included: it goes on as before)."""
    try:
        parsed = urllib.parse.urlsplit(text)
    except ValueError:
        return None
    if parsed.scheme.lower() in ('http', 'https') and parsed.netloc:
        return True, parsed.query
    if '://' in text or '?' not in text:
        return None
    host = re.split(r'[/?]', text, maxsplit=1)[0]
    if not re.fullmatch(RE_DOMAIN, host):
        return None
    return False, text.split('?', 1)[1].split('#', 1)[0]


RE_ALIAS = r'(.*?)\s*\<([0-9A-Za-z]{1,})\>'
RE_EMAIL = r'\b[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,7}\b'
RE_DOMAIN = r'\b([A-Za-z0-9-]+\.)+[A-Za-z]{2,7}\b'
RE_SCRIPT_FN = r'script\((.*)\)'

BIDI_CLASSES_RTL = frozenset({'R', 'AL', 'AN'})  # right-to-left letters (e.g. hebrew, arabic) and numbers
BIDI_CLASSES_REMOVED = frozenset({
    'LRE', 'RLE', 'LRO', 'RLO', 'PDF', 'LRI', 'RLI', 'FSI', 'PDI',  # explicit embeddings, overrides, isolates
    '',  # not assigned in python's version of unicode. The GUI toolkit might know it as right-to-left.
})
LRM = '\N{LEFT-TO-RIGHT MARK}'
BIDI_MARKS = LRM + '\N{RIGHT-TO-LEFT MARK}' + '\N{ARABIC LETTER MARK}'


def sanitize_label(label: str) -> str:
    # remove bidi controls, bidi marks and brackets < >
    _filter = lambda c: c not in '<>' + BIDI_MARKS and unicodedata.bidirectional(c) not in BIDI_CLASSES_REMOVED
    label = ''.join(filter(_filter, label))
    # normalize whitespaces
    label = ' '.join(label.split())
    # keep reasonable size
    label = label[:50].strip()
    if any(unicodedata.bidirectional(c) in BIDI_CLASSES_RTL for c in label):
        label = f'{LRM}{label}{LRM}'  # keep characters left to right
    return label


class PaymentIdentifierState(IntEnum):
    EMPTY = 0               # Initial state.
    INVALID = 1             # Unrecognized PI
    AVAILABLE = 2           # PI contains a payable destination
                            # payable means there's enough addressing information to submit to one
                            # of the channels Electrum supports (on-chain, lightning)
    NEED_RESOLVE = 3        # PI contains a recognized destination format, but needs an online resolve step
    LNURLP_FINALIZE = 4     # PI contains a resolved LNURLp, but needs amount and comment to resolve to a bolt11
    LNURLW_FINALIZE = 5     # PI contains resolved LNURLw, user needs to enter amount and initiate withdraw
    BOLT12_OFFER_FINALIZE = 8  # PI contains a bolt12 offer, but needs amount and comment to resolve to a bolt12 invoice
    ERROR = 50              # generic error
    NOT_FOUND = 51          # PI contains a recognized destination format, but resolve step was unsuccessful
    MERCHANT_ERROR = 52     # PI failed notifying the merchant after broadcasting onchain TX
    INVALID_AMOUNT = 53     # Specified amount not accepted


class PaymentIdentifierType(IntEnum):
    UNKNOWN = 0
    SPK = 1
    BIP21 = 2
    MULTILINE = 4
    BOLT11 = 5
    LNURL = 6  # before the resolve it's unknown if pi is LNURLP or LNURLW
    LNURLP = 7
    LNURLW = 8
    EMAILLIKE = 9
    OPENALIAS = 10
    LNADDR = 11
    DOMAINLIKE = 12
    # Platurum (BR-566, plan pay-parse v1 D2): two kinds that end at the parse, state INVALID, no network; `error` is
    # the sentence to show. LNURLAUTH: a login link (LUD-04; `self.lnurl` holds its URL, for BR-567); WEBLINK: an
    # http(s) link that carries no `lightning=` (the app does not open web links)
    LNURLAUTH = 13
    WEBLINK = 14
    BOLT12_OFFER = 15


class FieldsForGUI(NamedTuple):
    recipient: Optional[str]
    amount: Optional[int]
    description: Optional[str]
    validated: Optional[bool]
    comment: Optional[int]
    amount_range: Optional[Tuple[int, int]]


class PaymentIdentifier(Logger):
    """
    Takes:
        * bitcoin addresses or script
        * paytomany csv
        * openalias
        * bip21 URI
        * lightning-URI (containing bolt11 or lnurl)
        * lnurl-URI (lud17 lnurlw/lnurlp URI)
        * bolt11 invoice
        * bolt12 offer
        * lnurl
        * lightning address
    Platurum (BR-566):
        * bip21 URI whose one `lightning` parameter is an lnurl: that lnurl
        * login links (lud17 keyauth URI, or an lnurl whose URL has tag=login): LNURLAUTH, recognised, not acted on
        * web links (http(s):// or a scheme-less host.tld[/path]?query): the lnurl or bolt11 of their one `lightning`
          parameter (LUD-01's fallback); an http(s) link without one: WEBLINK, not a payment
    """

    def __init__(self, wallet: Optional['Abstract_Wallet'], text: str, *, openalias: bool = True):
        """`openalias` (Platurum, BR-249): False never looks up OpenAlias, whose DNS query goes to 8.8.8.8 past the
        proxy (dnssec.query): `name@domain` goes to its LNURL-pay server only, a bare domain is not found. The Android
        app passes False (qepiresolver.py); the default is Electrum's."""
        Logger.__init__(self)
        self._openalias = openalias
        self._state = PaymentIdentifierState.EMPTY
        self.wallet = wallet
        self.contacts = wallet.contacts if wallet is not None else None
        self.config = wallet.config if wallet is not None else None
        self.text = text.strip()
        self._type = PaymentIdentifierType.UNKNOWN
        self.error = None    # if set, GUI should show error and stop
        self.warning = None  # if set, GUI should ask user if they want to proceed
        # more than one of those may be set
        self.multiline_outputs = None
        self._is_max = False
        self.bolt11 = None  # type: Optional[Invoice]
        self.bip21 = None
        self.spk = None
        self.spk_is_address = False
        #
        self.emaillike = None
        self.domainlike = None
        self.openalias_data = None
        #
        self.lnurl = None  # type: Optional[str]
        self.lnurl_data = None # type: Optional[LNURLData]
        # Platurum (BR-193, plan lnurl-success D2): the parsed LUD-09/10 successAction of the payRequest callback's reply
        # (lnurl.parse_success_action), set by _do_finalize next to `bolt11`; None: nothing to show after paying
        self.lnurl_success_action = None  # type: Optional[dict]
        # Platurum (BR-249 F2): the words for a Lightning address whose server answered the FIRST request with an error
        # (set, as `error` too, only where OpenAlias is not looked up); None otherwise
        self.server_error = None  # type: Optional[str]
        # Platurum (BR-566, plan pay-parse v1 D4): the tag a LUD-17 link names ('payRequest' / 'withdrawRequest'), or
        # (BR-584, plan lnurl-safety v2 D3) the one a bech32 LNURL's URL names in its `tag` (LUD-08); the server's answer
        # must agree. None: the server's tag decides (a bech32 LNURL whose URL names no kind, in any carrier)
        self._lnurl_expected_tag = None  # type: Optional[str]
        #
        self.bolt12_offer = None  # type: Optional[bolt12.BOLT12Offer]

        self.parse(text)

    @property
    def type(self):
        return self._type

    def set_state(self, state: 'PaymentIdentifierState'):
        self.logger.debug(f'PI state {self._state.name} -> {state.name}')
        self._state = state

    @property
    def state(self):
        return self._state

    def need_resolve(self):
        return self._state == PaymentIdentifierState.NEED_RESOLVE

    def need_finalize(self):
        return self._state in [PaymentIdentifierState.LNURLP_FINALIZE, PaymentIdentifierState.BOLT12_OFFER_FINALIZE]

    def is_valid(self):
        return self._state not in [PaymentIdentifierState.INVALID, PaymentIdentifierState.EMPTY]

    def is_available(self):
        return self._state in [PaymentIdentifierState.AVAILABLE]

    def is_lightning(self):
        # Platurum (BR-616, plan check E6): an offer counts only for an offer itself — a BIP21 URI that carries one
        # (`lno=`) beside its address stays on-chain for the callers that pay it (the desktop's Send tab)
        return (bool(self.lnurl) or bool(self.bolt11)
                or (self._type == PaymentIdentifierType.BOLT12_OFFER and bool(self.bolt12_offer)))

    def is_onchain(self):
        if self._type in [PaymentIdentifierType.SPK, PaymentIdentifierType.MULTILINE,
                          PaymentIdentifierType.OPENALIAS]:
            return True
        if self._type in [PaymentIdentifierType.LNURLP, PaymentIdentifierType.BOLT11, PaymentIdentifierType.LNADDR,
                          PaymentIdentifierType.BOLT12_OFFER]:
            return bool(self.bolt11) and bool(self.bolt11.get_address())
        if self._type == PaymentIdentifierType.BIP21:
            return bool(self.bip21.get('address', None)) or (bool(self.bolt11) and bool(self.bolt11.get_address()))
        return False

    def is_multiline(self):
        return bool(self.multiline_outputs)

    def is_multiline_max(self):
        return self.is_multiline() and self._is_max

    def is_amount_locked(self):
        if self._type == PaymentIdentifierType.BIP21:
            return bool(self.bip21.get('amount'))
        elif self._type == PaymentIdentifierType.BOLT11:
            return bool(self.bolt11.get_amount_sat())
        elif self._type == PaymentIdentifierType.BOLT12_OFFER:
            return bool(self.bolt12_offer.offer_amount)
        elif self._type in [PaymentIdentifierType.LNURLP, PaymentIdentifierType.LNADDR]:
            # amount limits known after resolve, might be specific amount or locked to range
            if self.need_resolve():
                return False
            if self.need_finalize():
                self.logger.debug(f'lnurl f {self.lnurl_data.min_sendable_sat}-{self.lnurl_data.max_sendable_sat}')
                return not (self.lnurl_data.min_sendable_sat < self.lnurl_data.max_sendable_sat)
            return True
        elif self._type == PaymentIdentifierType.MULTILINE:
            return True
        else:
            return False

    def is_error(self) -> bool:
        return self._state >= PaymentIdentifierState.ERROR

    def get_error(self) -> str:
        return self.error

    def parse(self, text: str):
        # parse text, set self._type and self.error
        text = text.strip()
        if not text:
            return
        if outputs := self._parse_as_multiline(text):
            self._type = PaymentIdentifierType.MULTILINE
            self.multiline_outputs = outputs
            if self.error:
                self.set_state(PaymentIdentifierState.INVALID)
            else:
                self.set_state(PaymentIdentifierState.AVAILABLE)
        elif invoice_or_lnurl := maybe_extract_bech32_lightning_payment_identifier(text):
            if invoice_or_lnurl.startswith('lnurl'):
                self._parse_bech32_lnurl(invoice_or_lnurl)
            elif bolt12.is_offer(invoice_or_lnurl):
                self.logger.debug(f'BOLT12 offer')
                self._type = PaymentIdentifierType.BOLT12_OFFER
                # Platurum (BR-616, plan v2 Р2 + check N7): an offer split by `+` and a line break first went through
                # _parse_as_multiline, whose error about its lines is not this offer's
                self.error = None
                self.bolt12_offer, refusal = read_bolt12_offer(invoice_or_lnurl)
                if refusal:
                    self.error = refusal
                    self.set_state(PaymentIdentifierState.INVALID)
                    return
                self.set_state(PaymentIdentifierState.BOLT12_OFFER_FINALIZE)
            else:
                self._type = PaymentIdentifierType.BOLT11
                try:
                    self.bolt11 = Invoice.from_bech32(invoice_or_lnurl)
                except InvoiceError as e:
                    self.error = self._get_error_from_invoiceerror(e)
                    self.set_state(PaymentIdentifierState.INVALID)
                    self.logger.debug(f'Exception cause {e.args!r}')
                    return
                self.set_state(PaymentIdentifierState.AVAILABLE)
        elif lud17 := lud_17_link(text):
            scheme, lnurl_url = lud17
            # Platurum (BR-566, D3.3): keyauth://, or a `tag=login` on any LUD-17 link (login wins: no request, no money)
            if scheme == LNURL_AUTH_SCHEME or is_lnurl_auth_url(lnurl_url):
                self._set_lnurl_auth(lnurl_url)
                return
            self._type = PaymentIdentifierType.LNURL
            self.lnurl = lnurl_url
            # Platurum (BR-566, D4): the kind the scheme names, checked against the server's tag by _do_resolve
            self._lnurl_expected_tag = 'payRequest' if scheme == 'lnurlp' else 'withdrawRequest'
            self.set_state(PaymentIdentifierState.NEED_RESOLVE)
        elif text.lower().startswith(BITCOIN_BIP21_URI_SCHEME + ':') and (lnurl := self._bip21_lnurl(text)):
            # Platurum (BR-566, D3.4): a BIP21 whose one `lightning` parameter is an LNURL is that LNURL; its address
            # and amount are ignored (an on-chain fallback would turn a withdrawal into a payment to that address)
            self._parse_bech32_lnurl(lnurl)
        elif text.lower().startswith(BITCOIN_BIP21_URI_SCHEME + ':'):
            try:
                out = parse_bip21_URI(text)
            except InvalidBitcoinURI as e:
                self.error = _("Error parsing URI") + f":\n{e}"
                self.set_state(PaymentIdentifierState.INVALID)
                return
            self.bip21 = out
            self._type = PaymentIdentifierType.BIP21
            # check optional lightning in bip21, set self.bolt11 if valid
            bolt11 = out.get('lightning')
            if bolt11:
                try:
                    self.bolt11 = Invoice.from_bech32(bolt11)
                    # carry BIP21 onchain address in Invoice.outputs in case bolt11 doesn't contain a fallback
                    # address but the BIP21 URI has one.
                    if bip21_address := self.bip21.get('address'):
                        amount = self.bip21.get('amount', 0)
                        self.bolt11.outputs = [PartialTxOutput.from_address_and_value(bip21_address, amount)]
                except InvoiceError as e:
                    self.logger.debug(self._get_error_from_invoiceerror(e))
            elif lno := out.get('lno'):
                # Platurum (BR-616, plan v2 Р3): a BOLT12 offer in the URI (`lno=`); `lightning=` with an invoice, when
                # both are there, is taken above as before
                if not self._parse_bip21_offer(lno):
                    return
            elif not self.bip21.get('address'):
                # no address and no bolt11, invalid
                self.set_state(PaymentIdentifierState.INVALID)
                return
            self.set_state(PaymentIdentifierState.AVAILABLE)
        elif (carrier := web_link_query(text)) is not None and self._parse_web_link(text, *carrier):
            pass
        elif self._parse_output(text)[0]:
            scriptpubkey, is_address = self._parse_output(text)
            self._type = PaymentIdentifierType.SPK
            self.spk = scriptpubkey
            self.spk_is_address = is_address
            self.set_state(PaymentIdentifierState.AVAILABLE)
        elif self.contacts and (contact := self.contacts.by_name(text)):
            if contact['type'] == 'address':
                self._type = PaymentIdentifierType.BIP21
                self.bip21 = {
                    'address': contact['address'],
                    'label': contact['name']
                }
                self.set_state(PaymentIdentifierState.AVAILABLE)
            elif contact['type'] in ('openalias', 'lnaddress'):
                self._type = PaymentIdentifierType.EMAILLIKE
                self.emaillike = contact['address']
                self.set_state(PaymentIdentifierState.NEED_RESOLVE)
        elif re.match(RE_EMAIL, (maybe_emaillike := remove_uri_prefix(text, prefix=LIGHTNING_URI_SCHEME))):
            self._type = PaymentIdentifierType.EMAILLIKE
            self.emaillike = maybe_emaillike
            self.set_state(PaymentIdentifierState.NEED_RESOLVE)
        elif re.match(RE_DOMAIN, text):
            self._type = PaymentIdentifierType.DOMAINLIKE
            self.domainlike = text
            self.set_state(PaymentIdentifierState.NEED_RESOLVE)
        elif self.error is None:
            self._set_unknown(text)

    def _parse_bip21_offer(self, lno: str) -> bool:
        """Platurum (BR-616, plan v2 Р3): the offer of a BIP21 URI. An offer the wallet can pay is kept (whether it is
        taken instead of the address is the wallet's choice, QEInvoiceParser); one it cannot pay is dropped when the URI
        has an address (on-chain, as an unreadable `lightning=` invoice), else the URI is that refusal. A URI amount
        that differs from the offer's by more than 1 sat is refused as bip21.py refuses it for `lightning=`. False: the
        parse ended here (state INVALID, or the offer alone: BOLT12_OFFER_FINALIZE)."""
        offer, refusal = read_bolt12_offer(lno.strip().lower())
        address = self.bip21.get('address')
        if refusal:
            if address:
                self.logger.debug('bip21: the offer of the URI cannot be paid, its address is')
                return True
            self._type = PaymentIdentifierType.BOLT12_OFFER
            self.error = refusal
            self.set_state(PaymentIdentifierState.INVALID)
            return False
        amount_sat = self.bip21.get('amount')
        if amount_sat and offer.offer_amount is not None and abs(amount_sat * 1000 - offer.offer_amount) > 1000:
            self.error = _("Error parsing URI") + ":\nInconsistent lno field in bip21: amount"
            self.set_state(PaymentIdentifierState.INVALID)
            return False
        self.bolt12_offer = offer
        if not address:
            # `bitcoin:?lno=…` is the offer alone (plan v2 Р3): paid as an offer (its amount-free offer takes the URI's
            # amount into the field: self.bip21 stays), finalized as one on the desktop
            self._type = PaymentIdentifierType.BOLT12_OFFER
            self.set_state(PaymentIdentifierState.BOLT12_OFFER_FINALIZE)
            return False
        return True

    def _set_unknown(self, text: str) -> None:
        truncated_text = f"{text[:100]}..." if len(text) > 100 else text
        self.error = f"Unknown payment identifier:\n{truncated_text}"
        self.set_state(PaymentIdentifierState.INVALID)

    def _parse_bech32_lnurl(self, lnurl: str) -> None:
        """a bech32 LNURL (lower case, without `lightning:`): to be resolved, or — its URL has `tag=login` — a login"""
        self._type = PaymentIdentifierType.LNURL
        try:
            url = decode_lnurl(lnurl)
        except Exception as e:
            self.error = _("Error parsing LNURL") + f":\n{e}"
            self.set_state(PaymentIdentifierState.INVALID)
            return
        if is_lnurl_auth_url(url):
            self._set_lnurl_auth(url)
            return
        self.lnurl = url
        # Platurum (BR-584, plan lnurl-safety v2 D3): a URL that names its kind (LUD-08) is held to it, as a LUD-17 link
        self._lnurl_expected_tag = lnurl_kind_named(url)
        self.set_state(PaymentIdentifierState.NEED_RESOLVE)

    def _set_lnurl_auth(self, url: str) -> None:
        """Platurum (BR-566, D2 + check E1): a login link (LUD-04) is recognised, not acted on here: no request, no key.
        The phone opens its login window from `self.lnurl` (BR-567: qepiresolver.authRequested -> PaymentFlow
        .openLnurlAuth); the sentence is what the desktop shows (its Send tab, run_electrum), which has no login window
        (BR-567 plan v2 D6). It names the LNURL's own host — never the host of a link it was taken out of."""
        self._type = PaymentIdentifierType.LNURLAUTH
        self.lnurl = url
        host = host_for_text(host_of_url(url))
        self.error = _damaged_link_text() if not host else _(
            'This is a login link (LNURL-auth) for {}. Logging in to sites is not supported on the desktop yet.').format(host)
        self.set_state(PaymentIdentifierState.INVALID)

    @staticmethod
    def _bip21_lnurl(text: str) -> Optional[str]:
        """Platurum (BR-566, D3.4 + check E9): the LNURL of a BIP21 URI whose query has exactly one parameter named
        `lightning` in any letter case and its value is a bech32 LNURL; None otherwise (two of them, whatever their
        case, go to parse_bip21_URI as before: same name -> its Duplicate Key, different case -> the lower-case one)"""
        values = lightning_parameters(text.split('?', 1)[1] if '?' in text else '')
        if len(values) != 1:
            return None
        inner = maybe_extract_bech32_lightning_payment_identifier(values[0])
        return inner if inner and inner.startswith('lnurl') else None

    def _parse_web_link(self, text: str, has_scheme: bool, query: str) -> bool:
        """Platurum (BR-566, D3.5 + check E5, E6, E12): a web link (web_link_query). One `lightning` parameter (any
        letter case, any position) whose value is a bech32 LNURL or BOLT11 invoice: the link is that value (LUD-01's
        fallback; the invoice is beyond the brief's table, taken by the coordinator). Two or more: invalid, none is
        picked. One that is not: invalid, as before. None: an http(s) link is a web link; a scheme-less one is not taken
        here (False: the parse goes on as before)."""
        values = lightning_parameters(query)
        # Platurum (BR-616, plan v2 Р2): an offer in a web link's `lightning=` is not taken (unknown, as before)
        if len(values) == 1 and (inner := maybe_extract_bech32_lightning_payment_identifier(values[0])) \
                and not bolt12.is_offer(inner):
            self.parse(inner)
        elif len(values) >= 2:
            self.error = _("Error parsing URI") + ":\nDuplicate Key: 'lightning'"
            self.set_state(PaymentIdentifierState.INVALID)
        elif values:
            self._set_unknown(text)
        elif has_scheme:
            self._type = PaymentIdentifierType.WEBLINK
            self.error = _('This is a web link, not a payment link. The app does not open web links.')
            self.set_state(PaymentIdentifierState.INVALID)
        else:
            return False
        return True

    def resolve(self, *, on_finished: Callable[['PaymentIdentifier'], None]) -> None:
        assert self.need_resolve()
        coro = self._do_resolve(on_finished=on_finished)
        asyncio.run_coroutine_threadsafe(coro, get_asyncio_loop())

    @log_exceptions
    async def _do_resolve(self, *, on_finished: Callable[['PaymentIdentifier'], None] = None):
        try:
            if (self.emaillike or self.domainlike) and not self._openalias:
                await self._resolve_lightning_address()
            elif self.emaillike or self.domainlike:
                openalias_key = self.emaillike if self.emaillike else self.domainlike
                openalias_task = asyncio.create_task(self.resolve_openalias(openalias_key))

                # prefers lnurl over openalias if both are available
                # FIXME resolving openalias disregards the network proxy and leaks our IP to
                #       the DNS server. (see dnssec.query)
                lnurl = lightning_address_to_url(self.emaillike) if self.emaillike else None
                if lnurl is not None and (lnurl_result := await try_resolve_lnurlpay(lnurl)):
                    openalias_task.cancel()
                    self._type = PaymentIdentifierType.LNADDR
                    self.lnurl = lnurl
                    self.lnurl_data = lnurl_result
                    self.set_state(PaymentIdentifierState.LNURLP_FINALIZE)
                elif openalias_result := await openalias_task:
                    self.openalias_data = openalias_result
                    address = openalias_result.get('address')
                    try:
                        # this assertion error message is shown in the GUI
                        assert bitcoin.is_address(address), f"{_('Openalias address invalid')}: {address[:100]}"
                        scriptpubkey = bitcoin.address_to_script(address)
                        self._type = PaymentIdentifierType.OPENALIAS
                        self.spk = scriptpubkey
                        self.set_state(PaymentIdentifierState.AVAILABLE)
                    except Exception as e:
                        self.error = str(e)
                        self.set_state(PaymentIdentifierState.NOT_FOUND)
                else:
                    self.set_state(PaymentIdentifierState.NOT_FOUND)
            elif self.lnurl:
                try:
                    data = await request_lnurl(self.lnurl)
                except LNURLServerError:
                    raise  # its sentence is translated already, with the server's own reason
                except LNURLError as e:
                    self.error = self._first_request_error(e)
                    self.logger.error(f"_do_resolve() got error: {e!r}")
                    self.set_state(PaymentIdentifierState.ERROR)
                    return
                except (EOFError, TypeError, AttributeError, ValueError, RecursionError) as e:
                    # what lnurl.py lets through as it came: a proxy that hangs up in the middle of its greeting (EOFError)
                    # and a host name that cannot be looked up (UnicodeError, a ValueError) — nobody was asked; the others:
                    # a field of the answer that is not what it should be. Any other exception says nothing of the
                    # service: it is shown as it is, below
                    host = host_for_text(host_of_url(self.lnurl))
                    self.error = (_damaged_link_text() if not host
                                  else _('Could not connect: {}').format(host) if isinstance(e, (EOFError, UnicodeError))
                                  else _bad_answer_text(host))
                    self.logger.error(f"_do_resolve() got error: {e!r}")
                    self.set_state(PaymentIdentifierState.ERROR)
                    return
                if self._lnurl_expected_tag and self._lnurl_expected_tag != (
                        'payRequest' if isinstance(data, LNURL6Data) else 'withdrawRequest'):
                    # Platurum (BR-566, D4): `lnurlw://` answered by a payRequest never opens Pay (and back)
                    raise LNURLError(_("The service answered with a different kind of request than this link names, "
                                       "so it was not opened."))
                self.lnurl_data = data
                if isinstance(data, LNURL6Data):
                    self._type = PaymentIdentifierType.LNURLP
                    self.set_state(PaymentIdentifierState.LNURLP_FINALIZE)
                elif isinstance(data, LNURL3Data):
                    self._type = PaymentIdentifierType.LNURLW
                    self.set_state(PaymentIdentifierState.LNURLW_FINALIZE)
                else:
                    raise NotImplementedError(f"Invalid LNURL type? {data=}")
                self.logger.debug(f'LNURL data: {data!r}')
            else:
                self.set_state(PaymentIdentifierState.ERROR)
                return
        except Exception as e:
            self.error = str(e)
            self.logger.error(f"_do_resolve() got error: {e!r}")
            self.set_state(PaymentIdentifierState.ERROR)
        finally:
            if on_finished:
                on_finished(self)

    async def _resolve_lightning_address(self) -> None:
        """Platurum (BR-249): without OpenAlias. `name@domain` is asked of its LNURL-pay server (HTTPS, through the
        proxy) and of nothing else: no DNS query is made here. A bare domain, or a server that gives no LNURL-pay
        answer, is not found. A server that answers the first request with an error (the error status of LUD-06 in
        any letter case, or an HTTP error status) is shown with its reason, as the second step shows it (BR-271)."""
        lnurl = lightning_address_to_url(self.emaillike) if self.emaillike else None
        try:
            lnurl_result = await try_resolve_lnurlpay(lnurl, server_errors=True)
        except LNURLServerError as e:
            self.error = self.server_error = self._first_step_error(e.reason)
            self.set_state(PaymentIdentifierState.ERROR)
            return
        except LNURLError as e:  # BR-720: the proxy refuses the connection; `server_error` is what the page shows
            self.error = self.server_error = _proxy_refusal_text()
            self.logger.info(f"the first request of a lightning address failed: {e!r}")
            self.set_state(PaymentIdentifierState.ERROR)
            return
        if lnurl_result is None:
            self.set_state(PaymentIdentifierState.NOT_FOUND)
            return
        self._type = PaymentIdentifierType.LNADDR
        self.lnurl = lnurl
        self.lnurl_data = lnurl_result
        self.set_state(PaymentIdentifierState.LNURLP_FINALIZE)

    @staticmethod
    def _first_step_error(reason: Optional[str]) -> str:
        """Platurum (BR-249 F2): the recipient's server answered the first request with an error: its reason (as
        lnurl.safe_server_reason shows it) after the sentence of the second step (BR-271), our words without one"""
        if reason:
            return _("The recipient's server answered with an error:") + '\n' + reason
        return _("The recipient's server answered with an error.")

    def _first_request_error(self, e: LNURLError) -> str:
        """Platurum (BR-716): the first request of a bare LNURL (its kind is not known yet, so no «recipient») gave nothing
        to act on: in our words, the cause is in the log"""
        host = host_for_text(host_of_url(self.lnurl))
        if not host or isinstance(e.__context__, (aiohttp.InvalidURL, aiohttp.NonHttpUrlClientError)):
            # BR-720, BR-797 (ftp://….onion): the link's own URL, nobody was asked
            return _damaged_link_text()
        not_secure = _('The connection to {} would not be secure (no https), so the wallet did not connect.')
        if not lnurl_module._is_url_safe_enough_for_lnurl(self.lnurl):
            return not_secure.format(host)
        if isinstance(e, LNURLCallbackNotSecure) and e.host:
            return not_secure.format(e.host)
        if isinstance(e, LNURLCallbackNotSecure):
            return _bad_answer_text(host)
        return _lnurl_request_error(e, host) or str(e)

    def finalize(
        self,
        *,
        amount_sat: int = 0,
        comment: str | None = None,
        on_finished: Callable[['PaymentIdentifier'], None] = None,
        can_show_success_action: bool = False,
    ):
        """`can_show_success_action`: the caller shows the service's successAction after paying (the mobile GUI);
        a caller that cannot (the default: the desktop) gets a refusal before paying instead (plan lnurl-success D2)"""
        if self._state == PaymentIdentifierState.BOLT12_OFFER_FINALIZE:
            # Platurum (BR-616, plan v2 Р2): the desktop's Send tab finalizes what needs it; an offer is paid only by
            # the phone's offer window (LNWallet.pay_bolt12_offer) — said, nothing is sent
            self.error = _('Paying BOLT12 offers is not supported on the desktop yet.')
            self.set_state(PaymentIdentifierState.ERROR)
            if on_finished:
                on_finished(self)
            return
        assert self._state == PaymentIdentifierState.LNURLP_FINALIZE
        coro = self._do_finalize(amount_sat=amount_sat, comment=comment, on_finished=on_finished,
                                 can_show_success_action=can_show_success_action)
        asyncio.run_coroutine_threadsafe(coro, get_asyncio_loop())

    def _success_action_refusal(self, reason: str | None) -> str:
        """Platurum (BR-193, design §7-8 №8-10): the reply cannot be shown after paying -> not paid, said in our words"""
        domain = lnurl_pay_domain(address=self.emaillike, lnurl_url=self.lnurl)
        # the context of all 13 strings of the reply (QML: qsTranslate('SuccessAction', ...), E19)
        text = _('{} sent a reply that the app cannot show. So that you do not pay for nothing, the payment was not '
                 'sent and no money left your wallet. Let the recipient or the service know.',
                 context='SuccessAction').format(domain)
        if reason == 'unknown':
            text += '\n\n' + _('The app does not know this kind of reply.', context='SuccessAction')
        elif reason == 'damaged':
            text += '\n\n' + _('The reply of the service is damaged.', context='SuccessAction')
        return text

    @staticmethod
    def _no_invoice_error(reason: Optional[str]) -> str:
        """Platurum (BR-271): the recipient's server gave no invoice (an error status in any letter case, or an
        answer whose `pr` is empty, missing or not text): the server's own reason when it gave one (`reason`: as
        lnurl.safe_server_reason shows it), our words otherwise — never the bech32 failure of an empty string"""
        if reason:
            return _("The recipient's server answered with an error:") + '\n' + reason
        return _("The recipient's server sent no invoice.")

    @classmethod
    def _invoice_request_error(cls, e: LNURLError) -> str:
        """Platurum (BR-716): the request for the invoice failed: in the sentences the wallet has for it (those of an
        offer's request, offer_pay.py, and of BR-271), the cause is in the log"""
        kind, status = _lnurl_failure(e)
        if kind == 'proxy':
            return _proxy_refusal_text()
        if kind == 'unreachable':
            return _('The request for an invoice could not be sent to the recipient.')
        if kind == 'no_answer':
            return _('The recipient did not answer the request for an invoice. Try again later.')
        return cls._no_invoice_error(f'HTTP {status}' if kind == 'status' else None)

    @log_exceptions
    async def _do_finalize(
        self,
        *,
        amount_sat: int | None = None,
        comment: str | None = None,
        on_finished: Callable[['PaymentIdentifier'], None] | None = None,
        can_show_success_action: bool = False,
    ):
        from .invoices import Invoice
        refused_text = None  # Platurum (BR-716): once there is an invoice, what the person reads when it is refused
        try:
            if not self.lnurl_data:
                raise Exception("Unexpected missing LNURL data")

            if not (self.lnurl_data.min_sendable_sat <= amount_sat <= self.lnurl_data.max_sendable_sat):
                self.error = _('Amount must be between {} and {} sat.').format(
                    self.lnurl_data.min_sendable_sat, self.lnurl_data.max_sendable_sat)
                self.set_state(PaymentIdentifierState.INVALID_AMOUNT)
                return

            if self.lnurl_data.comment_allowed == 0:
                comment = None
            params = {'amount': amount_sat * 1000}
            if comment:
                params['comment'] = comment

            try:
                invoice_data = await callback_lnurl(self.lnurl_data.callback_url, params=params)
            except LNURLServerError as e:
                self.error = self._no_invoice_error(e.reason)
                self.set_state(PaymentIdentifierState.ERROR)
                return
            except LNURLError as e:
                self.error = self._invoice_request_error(e)
                self.logger.info(f"the request for the invoice failed: {e!r}")
                self.set_state(PaymentIdentifierState.ERROR)
                return

            bolt11_invoice = invoice_data.get('pr')
            if not isinstance(bolt11_invoice, str) or not bolt11_invoice.strip():
                self.error = self._no_invoice_error(safe_server_reason(invoice_data.get('reason')))
                self.set_state(PaymentIdentifierState.ERROR)
                return
            # the sentence qelnurlpay.py and offer_pay.py have for the same refusal
            refused_text = _("The recipient's invoice did not pass the checks, so nothing was paid.")
            invoice = Invoice.from_bech32(bolt11_invoice)
            if invoice.get_amount_sat() != amount_sat:
                raise Exception("lnurl returned invoice with wrong amount")
            # Platurum (BR-193, plan lnurl-success D2): the service's successAction, parsed BEFORE the invoice is
            # handed on (self.bolt11 stays None on a refusal, so nothing can be paid)
            try:
                success_action = parse_success_action(invoice_data.get('successAction'))
            except LNURLSuccessActionError as e:
                self.error = self._success_action_refusal(e.reason)
                self.set_state(PaymentIdentifierState.ERROR)
                return
            if success_action is not None and not can_show_success_action:
                self.error = self._success_action_refusal(None)
                self.set_state(PaymentIdentifierState.ERROR)
                return
            self.lnurl_success_action = success_action
            # this will change what is returned by get_fields_for_GUI
            self.bolt11 = invoice
            self.set_state(PaymentIdentifierState.AVAILABLE)
        except Exception as e:
            self.error = refused_text or _('The payment could not be made.')  # the cause is in the log
            self.logger.error(f"_do_finalize() got error: {e!r}")
            self.set_state(PaymentIdentifierState.ERROR)
        finally:
            if on_finished:
                on_finished(self)

    def get_onchain_outputs(self, amount):
        if self.multiline_outputs:
            return self.multiline_outputs
        elif self.spk:
            return [PartialTxOutput(scriptpubkey=self.spk, value=amount)]
        elif self.bip21:
            address = self.bip21.get('address')
            scriptpubkey, is_address = self._parse_output(address)
            assert is_address  # unlikely, but make sure it is an address, not a script
            return [PartialTxOutput(scriptpubkey=scriptpubkey, value=amount)]
        else:
            raise Exception('not onchain')

    def _parse_as_multiline(self, text: str) -> List[PartialTxOutput]:
        # filter out empty lines
        lines = text.split('\n')
        lines = [i for i in lines if i]
        is_multiline = len(lines) > 1
        outputs = []  # type: List[PartialTxOutput]
        errors = ''
        total = 0
        self._is_max = False
        for i, line in enumerate(lines):
            try:
                output = self.parse_address_and_amount(line)
                is_multiline = True  # we parsed a <script>/<address>,<amount> line
                outputs.append(output)
                if parse_max_spend(output.value):
                    self._is_max = True
                else:
                    assert output.value >= 0, 'no negative amounts allowed'
                    total += output.value
            except Exception as e:
                errors = f'{errors}line #{i}: {str(e)}\n'
                continue
        if is_multiline and errors:
            self.error = errors.strip() if errors else None
        self.logger.debug(f'multiline: {outputs!r}, {self.error}')
        return outputs

    def parse_address_and_amount(self, line: str) -> PartialTxOutput:
        try:
            x, y = line.split(',')
        except ValueError:
            raise Exception("expected two comma-separated values: (address, amount)") from None
        scriptpubkey, is_address = self._parse_output(x)
        if not scriptpubkey:
            raise Exception('Invalid address')
        amount = self.parse_amount(y)
        return PartialTxOutput(scriptpubkey=scriptpubkey, value=amount)

    def _parse_output(self, x: str) -> Tuple[Optional[bytes], bool]:
        try:
            address = self._parse_address_and_label(x)
            return bitcoin.address_to_script(address), True
        except Exception as e:
            pass
        try:
            m = re.match('^' + RE_SCRIPT_FN + '$', x)
            script = self.parse_script(str(m.group(1)))
            return script, False
        except Exception as e:
            pass

        return None, False

    @staticmethod
    def parse_script(x: str) -> bytes:
        script = bytearray()
        for word in x.split():
            if word[0:3] == 'OP_':
                opcode_int = opcodes[word]
                script += construct_script([opcode_int])
            else:
                bytes.fromhex(word)  # to test it is hex data
                script += construct_script([word])
        return bytes(script)

    def parse_amount(self, x: str) -> Union[str, int]:
        x = x.strip()
        if not x:
            raise Exception("Amount is empty")
        if parse_max_spend(x):
            return x
        p = pow(10, self.config.BTC_AMOUNTS_DECIMAL_POINT)
        try:
            return int(p * Decimal(x))
        except InvalidOperation:
            raise Exception("Invalid amount")

    def _parse_address_and_label(self, line: str):
        r = line.strip()
        m = re.match('^' + RE_ALIAS + '$', r)
        if m:
            alias = m.group(1)
            assert alias == sanitize_label(alias)
        address = str(m.group(2) if m else r)
        assert bitcoin.is_address(address)
        return address

    def _get_error_from_invoiceerror(self, e: 'InvoiceError') -> str:
        error = _("Error parsing Lightning invoice") + f":\n{e!r}"
        if e.args and len(e.args):
            arg = e.args[0]
            if isinstance(arg, BOLT11InvoiceException):
                error = _("Error parsing Lightning invoice") + f":\n{e}"
            elif isinstance(arg, IncompatibleOrInsaneFeatures):
                error = _("Invoice requires unknown or incompatible Lightning feature") + f":\n{e!r}"
        return error

    @classmethod
    def format_payto(_class, label, address):
        label = sanitize_label(label or '')
        if not label:
            return address
        return f'{label} <{address}>'

    def get_fields_for_GUI(self) -> FieldsForGUI:
        recipient = None
        amount = None
        description = None
        validated = None
        comment = None
        amount_range = None

        if (self.emaillike or self.domainlike) and self.openalias_data:
            key = self.emaillike if self.emaillike else self.domainlike
            address = self.openalias_data.get('address')
            name = self.openalias_data.get('name')
            description = name
            recipient = self.format_payto(key, address)

        elif self.bolt11:
            recipient, amount, description = self._get_bolt11_fields()

        # Platurum (BR-616 fix round 1, review A2 = B-F3): the offer's fields only for an offer itself, as is_lightning()
        # (check E6) — a BIP21 URI that carries one beside its address keeps its own fields below (it pays on-chain)
        elif self._type == PaymentIdentifierType.BOLT12_OFFER and self.bolt12_offer:
            offer_amount = self.bolt12_offer.offer_amount
            if offer_amount:
                amount = Decimal(offer_amount) / 1000  # msat->sat
            description = self.bolt12_offer.offer_description
            recipient = self.bolt12_offer.offer_issuer

        elif self.lnurl and self.lnurl_data:
            assert isinstance(self.lnurl_data, LNURL6Data), f"{self.lnurl_data=}"
            domain = urllib.parse.urlparse(self.lnurl).netloc
            description = self.lnurl_data.metadata_plaintext
            recipient = self.format_payto(description, domain)
            if self.lnurl_data.comment_allowed:
                comment = self.lnurl_data.comment_allowed
            if self.lnurl_data.min_sendable_sat:
                amount = self.lnurl_data.min_sendable_sat
                if self.lnurl_data.min_sendable_sat != self.lnurl_data.max_sendable_sat:
                    amount_range = (self.lnurl_data.min_sendable_sat, self.lnurl_data.max_sendable_sat)

        elif self.spk:
            pass

        elif self.multiline_outputs:
            pass

        elif self.bip21:
            label = self.bip21.get('label')
            address = self.bip21.get('address')
            recipient = self.format_payto(label, address)
            amount = self.bip21.get('amount')
            description = self.bip21.get('message')
            # TODO: use label as description? (not BIP21 compliant)
            # if label and not description:
            #     description = label

        return FieldsForGUI(recipient=recipient, amount=amount, description=description,
                            comment=comment, validated=validated, amount_range=amount_range)

    def _get_bolt11_fields(self):
        lnaddr = self.bolt11._lnaddr # TODO: improve access to lnaddr
        pubkey = lnaddr.pubkey.serialize().hex()
        for k, v in lnaddr.tags:
            if k == 'd':
                description = v
                break
        else:
            description = ''
        amount = lnaddr.get_amount_sat()
        return pubkey, amount, description

    async def resolve_openalias(self, key: str) -> Optional[dict]:
        parts = key.split(sep=',')  # assuming single line
        if parts and len(parts) > 0 and bitcoin.is_address(parts[0]):
            return None
        try:
            data = await self.contacts.resolve(key)  # TODO: don't use contacts as delegate to resolve openalias, separate.
            self.logger.debug(f'OA: {data!r}')
            return data
        except AliasNotFoundException as e:
            self.logger.info(f'OpenAlias not found: {repr(e)}')
            return None
        except Exception as e:
            self.logger.info(f'error resolving address/alias: {repr(e)}')
            return None

    def has_expired(self):
        if self.bolt11:
            return self.bolt11.has_expired()
        elif self._type == PaymentIdentifierType.BOLT12_OFFER and self.bolt12_offer:  # (fix round 1, A2: as above)
            return self.bolt12_offer.is_expired
        elif self.bip21:
            expires = self.bip21.get('exp') + self.bip21.get('time') if self.bip21.get('exp') else 0
            return bool(expires) and expires < time.time()
        return False


def invoice_from_payment_identifier(
    pi: 'PaymentIdentifier',
    wallet: 'Abstract_Wallet',
    amount_sat: Union[int, str],
    message: str | None = None
) -> Optional[Invoice]:
    assert pi.state in [PaymentIdentifierState.AVAILABLE,]
    assert pi.is_onchain() if amount_sat == '!' else True  # MAX should only be allowed if pi has onchain destination

    if pi.is_lightning() and not amount_sat == '!':
        invoice = pi.bolt11
        if not invoice:
            return
        if invoice._lnaddr.get_amount_msat() is None:
            invoice.set_amount_msat(int(amount_sat * 1000))
        return invoice
    else:
        outputs = pi.get_onchain_outputs(amount_sat)
        message = pi.bip21.get('message') if pi.bip21 else message
        return wallet.create_invoice(
            outputs=outputs,
            message=message,
            URI=pi.bip21,
        )


def script_to_string(script: bytes) -> str:
    """Convert script bytes to human-readable string for PI"""
    words = []
    for opcode, data, _pos in script_GetOp(script):
        if data is None:  # not a push opcode
            words.append(opcodes(opcode).name)
        elif data:
            words.append(data.hex())
        else:  # empty push
            words.append(opcodes.OP_0.name)
    s = ' '.join(words)
    assert PaymentIdentifier.parse_script(s) == script, f"{s} != {script.hex()}"
    return s


def outputs_to_multiline_csv(outputs: List[PartialTxOutput], config: 'SimpleConfig') -> str:
    lines = []
    for output in outputs:
        recipient = output.address or f'script({script_to_string(output.scriptpubkey)})'
        if parse_max_spend(output.value):
            amount = output.value
        else:
            amount = format_satoshis_plain(output.value, decimal_point=config.BTC_AMOUNTS_DECIMAL_POINT)
        lines.append(f'{recipient},{amount}')
    return '\n'.join(lines)
