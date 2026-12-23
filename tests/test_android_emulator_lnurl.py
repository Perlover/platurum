"""Platurum (BR-679, track emu-lnurl): the desktop cells of S29's harness parts — the stand's LNURL-pay service
(contrib/platurum/emulator/stand/lnurlpay.py) over real TLS with a CLN made here on a unix socket, the runner's side of it
(emutest/lnurlpay.py) and S29's own readings of a screen. Expected values are typed here by hand from LUD-01, LUD-06, LUD-12
and LUD-16; the app, Android and CLN itself are measured by the emulator's `make smoke|prove ONLY=S29`.
"""
import http.client
import importlib.util
import json
import os
import socket
import ssl
import sys
import tempfile
import threading
import types
import unittest

import certifi

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, 'contrib', 'platurum', 'emulator')
sys.path.insert(0, EMU)

from emutest import lnurlpay  # noqa: E402
from emutest.device import HarnessError  # noqa: E402

_spec = importlib.util.spec_from_file_location('stand_lnurlpay', os.path.join(EMU, 'stand', 'lnurlpay.py'))
stand = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(stand)

HOST = 'pemu.invalid'


class _Cln(threading.Thread):
    """a unix socket that answers every `invoice` with a bolt11 made of its number, and keeps the params it was sent"""

    def __init__(self, path):
        super().__init__(daemon=True)
        self.got = []
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(path)
        self.sock.listen(5)
        self.start()

    def run(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                req = json.loads(conn.recv(65536).decode())
                self.got.append((req['method'], req['params']))
                conn.sendall(json.dumps({'jsonrpc': '2.0', 'id': 1, 'result': {'bolt11': f'lnbcrt{len(self.got)}'}}).encode())


class TestTheService(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(dir='/tmp')
        cls.dir = os.path.join(cls.tmp.name, 'lnurl')
        os.mkdir(cls.dir)
        stand.make_certificates(cls.dir, HOST)
        cls.cln = _Cln(os.path.join(cls.tmp.name, 'rpc'))
        cls.server = stand.make_server(stand.Service(cls.dir, os.path.join(cls.tmp.name, 'rpc'), HOST, delay=0), 0)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        with open(os.path.join(cls.tmp.name, 'lnurl.json'), 'w') as f:
            json.dump({'host': HOST, 'port': 443, 'error': None}, f)
        cls.runner = lnurlpay.Service(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.cln.sock.close()
        cls.tmp.cleanup()

    def get(self, target, cafile=None, host=HOST):
        ctx = ssl.create_default_context(cafile=cafile or os.path.join(self.dir, 'ca.pem'))
        with socket.create_connection(('127.0.0.1', self.server.server_address[1]), timeout=10) as raw:
            with ctx.wrap_socket(raw, server_hostname=host) as s:
                s.sendall(f'GET {target} HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n'.encode())
                r = http.client.HTTPResponse(s)
                r.begin()
                return r.status, json.loads(r.read())

    def test_the_first_answer_of_a_lightning_address(self):
        self.assertEqual((200, {'tag': 'payRequest', 'callback': 'https://pemu.invalid/cb/p71', 'minSendable': 1000000,
                                'maxSendable': 200000000, 'commentAllowed': 64,
                                'metadata': '[["text/plain", "xqz p71"], ["text/identifier", "p71@pemu.invalid"]]'}),
                         self.get('/.well-known/lnurlp/p71'))

    def test_the_callback_an_honest_and_a_wrong_invoice(self):
        """what CLN is asked for, what the service answers and what the runner reads of it"""
        before = len(self.cln.got)
        honest = self.get('/cb/p72?amount=12345000&comment=29+4821%2037')
        wrong = self.get('/cb/m72?amount=1500000')
        asked = [(m, p['amount_msat'], p['label'].split('-')[0], p['deschashonly'], p['description'])
                 for m, p in self.cln.got[before:]]
        self.assertEqual([('invoice', 12345000, 'p72', True, '[["text/plain", "xqz p72"], ["text/identifier", "p72@pemu.invalid"]]'),
                          ('invoice', 15000000, 'm72', True, '[["text/plain", "xqz m72"], ["text/identifier", "m72@pemu.invalid"]]')],
                         asked)
        self.assertEqual([(200, f'lnbcrt{before + 1}', {'tag': 'message', 'message': 'xqz ok p72'}),
                          (200, f'lnbcrt{before + 2}', {'tag': 'message', 'message': 'xqz ok m72'})],
                         [(s, b['pr'], b['successAction']) for s, b in (honest, wrong)])
        self.assertEqual([('12345000', '29 4821 37', 12345000), ('1500000', None, 15000000)],
                         [(r['amount'], r['comment'], r['invoice']['msat'])
                          for n in ('p72', 'm72') for r in self.runner.callbacks(n)])

    def test_an_amount_out_of_the_range_gets_no_invoice(self):
        before = len(self.cln.got)
        got = [self.get('/cb/p73' + q) for q in ('?amount=12345', '?amount=200000001', '?amount=1e6', '')]
        self.assertEqual([(200, {'status': 'ERROR', 'reason': 'xqz range'})] * 4, got)
        self.assertEqual((0, [('12345', None), ('200000001', None), ('1e6', None), (None, None)]),
                         (len(self.cln.got) - before, [(r['amount'], r['invoice']) for r in self.runner.callbacks('p73')]))

    def test_another_name_is_not_found(self):
        self.assertEqual([404] * 4, [self.get(t)[0] for t in ('/.well-known/lnurlp/x71', '/cb/p', '/p71', '/')])

    def test_only_the_runs_ca_and_the_name_are_trusted(self):
        """the stimulus is needed (certifi's list alone refuses the service) and is no «verification off» (another name is
        refused with the run's CA too)"""
        got = []
        for kw in ({'cafile': certifi.where()}, {'host': 'other.invalid'}):
            with self.assertRaises(ssl.SSLCertVerificationError) as e:
                self.get('/.well-known/lnurlp/p74', **kw)
            got.append(e.exception.verify_message)
        self.assertEqual((True, True), ('unable to get local issuer' in got[0] or 'self-signed' in got[0],
                                        'Hostname mismatch' in got[1]), got)

    def test_the_cas_key_is_gone(self):
        self.assertEqual(['ca.pem', 'server.key', 'server.pem'],
                         [n for n in sorted(os.listdir(self.dir)) if n.endswith(('.key', '.pem'))])


class TestTheRunnersSide(unittest.TestCase):
    def test_the_code_of_lud_01(self):
        """the example of LUD-01"""
        self.assertEqual('LNURL1DP68GURN8GHJ7UM9WFMXJCM99E3K7MF0V9CXJ0M385EKVCENXC6R2C35XVUKXEFCV5MKVV34X5EKZD3EV56NYD3HXQURZEPEXEJ'
                         'XXEPNXSCRVWFNV9NXZCN9XQ6XYEFHVGCXXCMYXYMNSERXFQ5FNS',
                         lnurlpay.encode_lnurl('https://service.com/api?q=3fc3645b439ce8e7f2553a69e5267081d96dcd340693afabe04be7b0'
                                               'ccd178df').upper())

    def test_a_stand_without_the_service_names_why(self):
        got = []
        for info in (None, {'host': HOST, 'port': 443, 'error': 'its container did not start'}):
            with tempfile.TemporaryDirectory() as tmp:
                if info:
                    with open(os.path.join(tmp, 'lnurl.json'), 'w') as f:
                        json.dump(info, f)
                with self.assertRaises(HarnessError) as e:
                    lnurlpay.Service(tmp)
                got.append(str(e.exception))
        self.assertEqual(['the stand wrote no lnurl.json (a stand of before BR-679)',
                          'the LNURL-pay service is not in the stand: its container did not start'], got)

    def test_the_apps_list_of_cas_there_and_back(self):
        shipped, ca = b'A\n-----END-----\n', b'-----BEGIN-----\nCA\n-----END-----\n'
        longer = lnurlpay.with_ca(shipped, ca)
        self.assertEqual((b'A\n-----END-----\n\n-----BEGIN-----\nCA\n-----END-----\n', longer, shipped, shipped),
                         (longer, lnurlpay.with_ca(longer, ca), lnurlpay.without_ca(longer, ca),
                          lnurlpay.without_ca(shipped, ca)))

    def test_invoices_of_one_name_only(self):
        cln = types.SimpleNamespace(call=lambda method: {'invoices': [
            {'label': 'p7-1', 'status': 'paid', 'amount_received_msat': 12345000},
            {'label': 'p71-2', 'status': 'paid', 'amount_received_msat': 1}, {'label': 'p7-3', 'status': 'unpaid'}, {}]})
        self.assertEqual([('paid', 12345000), ('unpaid', None)], lnurlpay.invoices(cln, 'p7'))

    def test_a_held_link_keeps_the_bytes_until_released(self):
        far = socket.create_server(('127.0.0.1', 0))
        link = lnurlpay.Link(far.getsockname()[1], 0)
        a = socket.create_connection(('127.0.0.1', link.port), timeout=10)
        b, _ = far.accept()
        b.settimeout(10)
        try:
            a.sendall(b'one')
            first = b.recv(10)
            link.hold()
            a.sendall(b'two')
            b.settimeout(0.5)
            try:
                held = b.recv(10)
            except socket.timeout:
                held = 'nothing'
            b.settimeout(10)
            link.release()
            then = b.recv(10)
            b.sendall(b'back')
            back = a.recv(10)
        finally:
            for s in (a, b, far):
                s.close()
            link.close()
        self.assertEqual((b'one', 'nothing', b'two', b'back'), (first, held, then, back))


def _item(depth, cls, name='', **kw):
    return {'depth': depth, 'class': cls, 'name': name, 'rect': kw.pop('rect', [0, 0, 10, 10]), 'opacity': 1.0, **kw}


# the tree of the page by hand, in the probe's form (depth first): the classes as an evidence tree of S25 names them
PAGE = [_item(0, 'QQuickRootItem'), _item(4, 'StackView_QMLTYPE_122_QML_232'), _item(5, 'LnurlPayPage_QMLTYPE_370'),
        _item(6, 'M3DetailRow_QMLTYPE_256', 'lnurlRecipient', text='p71@pemu.invalid'),
        _item(6, 'M3DetailRow_QMLTYPE_256', 'lnurlProvider', text='pemu.invalid'),
        _item(6, 'M3DetailRow_QMLTYPE_256', 'lnurlDescription', text='xqz p71')]
BUTTON = _item(6, 'M3Button_QMLTYPE_9', 'lnurlPay', text='Pay...', enabled=True, rect=[0, 100, 50, 20])
STATUS = [_item(6, 'M3InfoText_QMLTYPE_7', 'lnurlStatus', text='Payment succeeded'),
          _item(7, 'M3Text_QMLTYPE_2', text='Payment succeeded')]


class TestS29Readings(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        from emutest import runner
        cls.s29 = runner.load_scenario('S29')

    def watch(self, *trees):
        left = list(trees)
        w = self.s29.Watch(types.SimpleNamespace(tree=lambda: left.pop(0)))
        for _ in trees:
            w.look()
        return w.progress, w.foreign

    def test_the_page_as_a_person_reads_it(self):
        want = {'pages': ['LnurlPayPage'], 'popups': [], 'recipient': 'p71@pemu.invalid', 'provider': 'pemu.invalid',
                'description': 'xqz p71', 'status': None, 'progress': None, 'pay': 'Pay...', 'enabled': True, 'reply': []}
        self.assertEqual(want, self.s29.window(PAGE + [BUTTON]))

    def test_the_watch_tells_the_page_from_what_is_not_it(self):
        ask = [_item(1, 'QQuickPopupItem', title='Pay lightning invoice?')]
        other = [_item(1, 'QQuickPopupItem', title='Error')]
        going = [_item(6, 'M3Text_QMLTYPE_2', 'lnurlProgressText', text='Paying…')]
        replaced = PAGE[:2] + [_item(5, 'InvoicesPage_QMLTYPE_12')]
        got = {'alone': self.watch(PAGE + ask, PAGE + going, PAGE), 'the question again': self.watch(PAGE, PAGE + ask),
               'an error dialog': self.watch(PAGE + other), 'replaced': self.watch(PAGE, replaced)}
        self.assertEqual({'alone': (['Paying…'], []), 'the question again': ([], ['dialog «Pay lightning invoice?»']),
                          'an error dialog': ([], ['dialog «Error»']),
                          'replaced': ([], ['InvoicesPage', 'no LNURL-pay page'])}, got)

    def test_a_second_notice_is_counted_the_pages_own_is_not(self):
        snack = [_item(1, 'QQuickItem'), _item(2, 'M3Text_QMLTYPE_2', text='Payment succeeded')]
        self.assertEqual((0, 1), (self.s29.other_notices(PAGE + STATUS), self.s29.other_notices(PAGE + STATUS + snack)))

    def test_a_snackbar_over_the_button_is_seen(self):
        """(measured, prove 1f84e98f7-20261223-113207: a tap on «Next» fell on the snackbar over it)"""
        label = [_item(7, 'QQuickText', text='Pay...', rect=[5, 105, 40, 10])]
        snack = [_item(2, 'M3Text_QMLTYPE_2', text='New transaction', rect=[0, 90, 80, 25])]
        above = [_item(2, 'M3Text_QMLTYPE_2', text='New transaction', rect=[0, 60, 80, 25])]
        i = len(PAGE)
        self.assertEqual({'alone': [], 'over it': ['New transaction'], 'above it': []},
                         {'alone': self.s29.covering(PAGE + [BUTTON] + label, i),
                          'over it': self.s29.covering(PAGE + [BUTTON] + label + snack, i),
                          'above it': self.s29.covering(PAGE + [BUTTON] + label + above, i)})

    def test_a_wrong_invoice_that_was_not_made(self):
        """the app that asks for another sum, or twice, is a red of the scenario, a service without an invoice an error of the
        stand (measured, prove 1f84e98f7-20261223-095725: s29-amount-lost ended as a harness error)"""
        good = {'amount': '1500000', 'invoice': {'label': 'm7-1', 'msat': 15000000}}
        got = [self.s29.not_produced(c)[:11] for c in ([good], [{'amount': '1500', 'invoice': None}], [good, good], [])]
        with self.assertRaises(HarnessError):
            self.s29.not_produced([{'amount': '1500000', 'invoice': None}])
        self.assertEqual(['', 'not reached', 'not reached', 'not reached'], got)

    def test_the_faults_and_the_checks(self):
        """every fault file of S29 names the check the scenario gives it; every check has one; the numbers by hand"""
        files = {}
        for n in os.listdir(os.path.join(EMU, 'faults')):
            if n.startswith('s29-') and n != 's29-stand-ca.json':
                with open(os.path.join(EMU, 'faults', n), encoding='utf-8') as f:
                    d = json.load(f)
                files[d['id']] = d['check']
        self.assertEqual({'s29-text-lost': 's29.page', 's29-early-outcome': 's29.paying', 's29-page-replaced': 's29.same_page',
                          's29-outcome-silent': 's29.outcome', 's29-reply-lost': 's29.reply', 's29-snackbar-too': 's29.once',
                          's29-amount-lost': 's29.service.amount', 's29-comment-lost': 's29.service.comment',
                          's29-asks-plus-sat': 's29.cln.received', 's29-label-lost': 's29.history',
                          's29-refusal-silent': 's29.refused', 's29-invoice-trusted': 's29.refused.unpaid'}, files)
        self.assertEqual((files, 12, ('12345', '12345000', '-12 345'), ('1500', '1500000', 15000000)),
                         (self.s29.FAULTS, len(set(self.s29.NAMED)), (self.s29.ASKED, self.s29.ASKED_MSAT, self.s29.ASKED_ROW),
                          (self.s29.WRONG_ASKED, self.s29.WRONG_ASKED_MSAT, self.s29.WRONG_MSAT)))


if __name__ == '__main__':
    unittest.main()
