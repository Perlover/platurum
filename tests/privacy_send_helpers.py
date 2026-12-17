"""Platurum, track privacy-send (board items BR-249, BR-276): the stand-ins the cells of the track share.

- Dns: every way the code reaches DNS, replaced and counted — dnssec.query (what OpenAlias asks:
  contacts.Contacts._resolve_openalias), and under it dnspython's raw TCP and UDP queries and its stub resolver (what
  dnssec.query itself sends: the query to Google's server, then the system resolver). dnssec.query answers «no record,
  not validated» (what the phone gets), after letting the caller's other tasks run once, as a real query does while it
  waits for the network; the three below it raise, and are counted all the same.
- NetHttp: Network.async_send_http_on_proxy replaced, as tests/test_lnurl_success.py _Http (the call recorded, the
  reply given as JSON), but it lets the caller's other tasks run once before it answers, as a real request does: the
  OpenAlias task that Electrum starts next to the LNURL request runs as far as its DNS query.
- HttpStatus: the session under Network.async_send_http_on_proxy replaced (electrum.network.make_aiohttp_session).
  The REAL async_send_http_on_proxy and its default on_finish run, and aiohttp's OWN ClientResponse.ok and
  raise_for_status decide on the status of the answer; the request is recorded.
- run_what_was_started: the cell's counting window stays open while the loop runs on, so that a lookup the code
  STARTED and did not await (a task of its own: on a path that never yields it would run only after `with Dns()` had
  closed, and be counted by nobody) is counted all the same (review-1 F1).
"""
import asyncio
import contextlib
import json
from unittest import mock

import aiohttp
import dns.asyncquery
import dns.asyncresolver
import dns.exception
import multidict
import yarl

from electrum import dnssec
from electrum.network import Network


async def run_what_was_started(steps: int = 50) -> None:
    """inside `with Dns()`, after the call under test: the loop runs `steps` more steps (Electrum's OpenAlias task,
    started and not awaited, reaches dnssec.query in its first step)"""
    for _ in range(steps):
        await asyncio.sleep(0)


class Dns(contextlib.ExitStack):
    def __init__(self):
        super().__init__()
        self.calls = []

    def __enter__(self):
        super().__enter__()

        async def query(url, rtype):
            self.calls.append(('dnssec.query', url, rtype))
            await asyncio.sleep(0)
            return [], False

        def below(name):
            async def f(*args, **kwargs):
                self.calls.append((name, str(args[0]) if args else None))
                raise dns.exception.DNSException('no DNS in a cell')
            return f
        self.enter_context(mock.patch.object(dnssec, 'query', new=query))
        self.enter_context(mock.patch.object(dns.asyncquery, 'tcp', new=below('dns.asyncquery.tcp')))
        self.enter_context(mock.patch.object(dns.asyncquery, 'udp', new=below('dns.asyncquery.udp')))
        self.enter_context(mock.patch.object(dns.asyncresolver, 'resolve', new=below('dns.asyncresolver.resolve')))
        return self


class NetHttp(contextlib.ExitStack):
    def __init__(self, reply):
        super().__init__()
        self.reply = reply
        self.calls = []

    def __enter__(self):
        super().__enter__()

        async def send(method, url, **kwargs):
            self.calls.append((method, url, kwargs.get('params')))
            await asyncio.sleep(0)
            return json.dumps(self.reply)
        self.enter_context(mock.patch.object(Network, 'async_send_http_on_proxy', new=send))
        return self


class _Response:
    """an answer as aiohttp's session.get gives it; `ok` and `raise_for_status` are aiohttp's own"""
    ok = aiohttp.ClientResponse.ok
    raise_for_status = aiohttp.ClientResponse.raise_for_status

    def __init__(self, url, status, reason, body):
        headers = multidict.CIMultiDictProxy(multidict.CIMultiDict())
        self.status, self.reason, self._body = status, reason, body
        self.request_info = aiohttp.RequestInfo(yarl.URL(url), 'GET', headers, yarl.URL(url))
        self.history = ()
        self.headers = headers
        self._in_context = True  # inside `async with session.get(...)`, as in async_send_http_on_proxy

    async def text(self):
        return self._body

    @property
    def content(self):
        """the body as aiohttp's StreamReader gives it to read_http_body (upstream #11396: the default reader of
        async_send_http_on_proxy reads bytes, capped)"""
        body = self._body.encode('utf-8') if isinstance(self._body, str) else bytes(self._body)

        class Content:
            async def iter_any(self):
                if body:
                    yield body
        return Content()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class HttpStatus(contextlib.ExitStack):
    def __init__(self, status, reason, body=''):
        super().__init__()
        self.status, self.reason, self.body = status, reason, body
        self.calls = []
        self.allow_redirects = []   # BR-589 (plan lnurl-safety v2 D2b): what each get asked of the session

    def __enter__(self):
        super().__enter__()
        outer = self

        class Session:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            def get(self, url, params=None, headers=None, allow_redirects=True):
                outer.calls.append(('get', url, params))
                outer.allow_redirects.append(allow_redirects)
                return _Response(url, outer.status, outer.reason, outer.body)

        self.enter_context(mock.patch('electrum.network.make_aiohttp_session',
                                      new=lambda proxy, timeout=None, middlewares=(): Session()))
        return self
