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
from unittest import mock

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


def notice(y, enabled=True, opacity=1.0):
    """the app's notice at `y`, as an evidence tree names its parts (e5a313c46-20261214-050350): its text narrower than it"""
    kw = dict(enabled=enabled, opacity=opacity)
    return [_item(3, 'NotificationPopup_QMLTYPE_89', rect=[0, y, 90, 25], **kw),
            _item(4, 'QQuickRectangle_QML_90', rect=[10, y, 70, 25], **kw),
            _item(5, 'QQuickMouseArea_QML_91', 'snackbarTouch', rect=[10, y, 70, 25], **kw),
            _item(7, 'M3Text_QMLTYPE_10', text='New transaction: received 10\u00a0000 sat', rect=[20, y + 5, 50, 15], **kw)]


class _Files:
    """a device that holds the app's list of CAs and a hosts file; what it refuses is the case's"""
    SHIPPED = b'-----BEGIN CERTIFICATE-----\nSHIPPED\n'

    def __init__(self, puts=9, found=True, umounts=True):
        self.bundle, self.mounted, self.puts, self.found, self.umounts = self.SHIPPED, False, puts, found, umounts

    def get(self, path):
        return self.bundle

    def put(self, path, data):
        self.puts -= 1
        if self.puts < 0:
            raise HarnessError('writing failed')
        self.bundle = data

    def adb(self, *args, data=None):
        pass

    def shell(self, cmd, check=True):
        if 'umount' in cmd:
            self.mounted = self.mounted and not self.umounts
        elif 'mount -o bind' in cmd:
            self.mounted = True
        elif cmd.startswith('ping'):
            return f'PING {HOST} (10.0.2.2) 56(84) bytes of data.' if self.found and self.mounted else f'ping: unknown host {HOST}'
        elif cmd.startswith('cat /system/etc/hosts'):
            return '127.0.0.1 localhost\n' + (f'10.0.2.2 {HOST}\n' if self.mounted else '')
        return ''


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

    def test_the_surface_of_a_notice_covers_too(self):
        """a button under the edge of the notice, beside its text, does not get the tap; a notice that goes takes none"""
        button = {**BUTTON, 'text': 'Next', 'rect': [0, 100, 15, 20]}
        got = {k: (self.s29.covering(PAGE + [button] + n, len(PAGE)), self.s29.notice(PAGE + [button] + n))
               for k, n in {'over it': notice(90), 'above it': notice(50), 'going': notice(90, enabled=False),
                            'coming': notice(50, opacity=0.4), 'none': []}.items()}
        words = 'New transaction: received 10 000 sat'
        self.assertEqual({'over it': (['the surface of a notice'], words), 'above it': ([], words), 'going': ([], None),
                          'coming': ([], None), 'none': ([], None)}, got)

    # --- the judges (BR-717): each is fed by hand what CLN or the page may hold ---
    def run_of(self, **ctx):
        return self.s29.Run(types.SimpleNamespace(measure={}, save_evidence=lambda name: name, **ctx), None, None)

    def judged(self, cid, method, *args):
        r = self.run_of()
        getattr(r, method)(*args)
        return r.got[cid].ok

    def test_the_judge_of_what_cln_received(self):
        rows = {'paid': [('paid', 12345000)], 'one sat more': [('paid', 12346000)], 'unpaid': [('unpaid', None)],
                'twice': [('paid', 12345000)] * 2, 'none': [], 'a second one unpaid': [('paid', 12345000), ('unpaid', None)]}
        self.assertEqual({'paid': True, 'one sat more': False, 'unpaid': False, 'twice': False, 'none': False,
                          'a second one unpaid': False},
                         {k: self.judged('s29.cln.received', 'judge_received', v) for k, v in rows.items()})

    def test_the_judge_of_the_refused_invoice(self):
        rows = {'unpaid': [('unpaid', None)], 'paid': [('paid', 15000000)], 'none': [], 'expired': [('expired', None)],
                'a second one paid': [('unpaid', None), ('paid', 1500000)]}
        self.assertEqual({'unpaid': True, 'paid': False, 'none': False, 'expired': False, 'a second one paid': False},
                         {k: self.judged('s29.refused.unpaid', 'judge_unpaid', v) for k, v in rows.items()})

    def test_the_judge_of_a_payment_on_its_way(self):
        asks, pays = 'Requesting an invoice from the recipient…', 'Paying…'

        def held(progress, statuses, pay=None):
            return self.judged('s29.paying', 'judge_held', types.SimpleNamespace(progress=progress, last={'pay': pay}), statuses, [])
        self.assertEqual({'as it should': True, 'an outcome at one look': False, 'no «Requesting…»': False, 'never «Paying…»': False,
                          'the other way round': False, 'a button': False},
                         {'as it should': held([asks, pays], [None, None]),
                          'an outcome at one look': held([asks, pays], [None, 'Payment succeeded', None]),
                          'no «Requesting…»': held([pays], [None]), 'never «Paying…»': held([asks], [None]),
                          'the other way round': held([pays, asks], [None]), 'a button': held([asks, pays], [None], 'Done')})

    def test_what_was_not_judged_is_red(self):
        r = self.run_of()
        r.judge_received([('paid', 12345000)])
        got = {c.id: (c.ok, c.kind) for c in r.checks()}
        self.assertEqual((13, ['s29.cln.received'], {(False, 'missing')}),
                         (len(got), [k for k, v in got.items() if v[0]], {v for v in got.values() if not v[0]}))

    def press(self, *screens):
        """the real press over these screens, one a look: (s29.button_free, the record of the press, taps); 5 s a look"""
        left, taps, clock = list(screens), [], [0.0]
        r = self.run_of(tree=lambda: left.pop(0) if len(left) > 1 else left[0], tap_item=lambda it: taps.append(it['text']))
        with mock.patch.multiple(self.s29.time, time=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + 5)):
            try:
                r.press(lambda its: len(PAGE), 'Next')
            except HarnessError:
                taps.append('an error')
        c = r.got['s29.button_free']
        p = r.presses[0]
        return (c.ok, c.kind), (p['looks'], p['covered_s'], p['under']), taps

    def test_a_notice_over_a_button_is_red_and_counted(self):
        button = {**BUTTON, 'text': 'Next'}
        free, over = PAGE + [button] + notice(50), PAGE + [button] + notice(90)
        words = ['New transaction: received 10 000 sat', 'the surface of a notice']
        self.assertEqual({'above it': ((True, 'assert'), (1, 0.0, []), ['Next']),
                          'over it, then gone': ((False, 'assert'), (3, 10.0, words), ['Next']),
                          'over it for good': ((False, 'assert'), (6, 25.0, words), ['an error']),
                          'no notice at all': ((False, 'missing'), (1, 0.0, []), ['Next'])},
                         {'above it': self.press(free), 'over it, then gone': self.press(over, over, PAGE + [button]),
                          'over it for good': self.press(over), 'no notice at all': self.press(PAGE + [button])})

    def test_done_leads_to_the_wallets_page(self):
        """the real one_notice: 1 s a look, the press of «Done» changes the page"""
        done = PAGE + STATUS + [{**BUTTON, 'text': 'Done'}]
        root, other = (PAGE[:2] + [_item(5, f'{n}_QMLTYPE_12')] for n in ('WalletMainView', 'InvoicesPage'))
        moving = root + [_item(5, 'LnurlPayPage_QMLTYPE_370')]
        got = {}
        for label, after in {'the wallet': [moving, root], 'another page': [other], 'it stays': [done]}.items():
            clock, now = [0.0], {'screens': [done]}

            def tree():
                clock[0] += 1
                return now['screens'].pop(0) if len(now['screens']) > 1 else now['screens'][0]

            def wait_for(pred, timeout, step=1.0):
                return next((v for v in (pred(tree()) for _ in range(int(timeout))) if v), None)
            ctx = types.SimpleNamespace(tree=tree, wait_for=wait_for, tap_item=lambda it: now.update(screens=list(after)))
            with mock.patch.multiple(self.s29.time, time=lambda: clock[0], sleep=lambda s: None):
                got[label] = self.s29.one_notice(ctx)
        self.assertEqual({k: {'notices': 0, 'over_done': [], 'then': v} for k, v in {
            'the wallet': ['WalletMainView'], 'another page': ['InvoicesPage'], 'it stays': ['LnurlPayPage']}.items()}, got)

    # --- the stimulus ---
    def stimulus(self, dev, steps):
        """the real with_stimulus over a device of files: (what came of it, the device after it)"""
        ctx = types.SimpleNamespace(dev=dev, measure={}, evidence_n=0, write_text=lambda name, text: None,
                                    save_evidence=lambda name: name,
                                    faults={'s29-stand-ca': {'harness': {'ca_append': 'cacert.pem'}}})
        service = types.SimpleNamespace(host=HOST, ca=lambda: b'-----BEGIN CERTIFICATE-----\nRUN\n')
        r = self.s29.Run(ctx, types.SimpleNamespace(log_tail=lambda: 'log'), service)
        r.judge('s29.page', False, 'no page')
        try:
            out = self.s29.with_stimulus(ctx, r, lambda: steps(dev))
        except Exception as e:
            out = (type(e).__name__, str(e), e.checks[0].id, e.checks[0].ok, len(e.checks))
        return out, (dev.bundle == _Files.SHIPPED, dev.mounted)

    def test_the_stimulus_is_taken_back_or_it_is_an_error(self):
        def fail(dev):
            raise HarnessError('no field')
        there = lambda dev: (dev.bundle.endswith(b'RUN\n'), dev.mounted)  # noqa: E731
        got = {'all well': self.stimulus(_Files(), there), 'the steps fail': self.stimulus(_Files(), fail),
               'half of it in place': self.stimulus(_Files(found=False), there),
               'the hosts file stays': self.stimulus(_Files(umounts=False), there),
               'the list stays': self.stimulus(_Files(puts=1), there),
               'the steps fail and the list stays': self.stimulus(_Files(puts=1), fail)}
        # (by hand: the red judged before the error is the first of the thirteen checks)
        red, left = ('s29.page', False, 13), 'the stimulus was not taken back: '
        hosts = "the device's hosts file is not its own: '127.0.0.1 localhost\\n10.0.2.2 pemu.invalid\\n'"
        cas = "the app's list of CAs: HarnessError: writing failed"
        self.assertEqual({'all well': (True, True), 'the steps fail': ('HarnessError', 'no field', *red),
                          'half of it in place': ('HarnessError', "the device does not find pemu.invalid at 10.0.2.2: 'ping: "
                                                                  "unknown host pemu.invalid'", *red),
                          'the hosts file stays': ('HarnessError', f'S29: {left}{hosts}', *red),
                          'the list stays': ('HarnessError', f'S29: {left}{cas}', *red),
                          'the steps fail and the list stays': (
                              'HarnessError', f'S29: HarnessError: no field; then {left}{cas}', *red)},
                         {k: v for k, (v, _dev) in got.items()})
        self.assertEqual({'all well': (True, False), 'the steps fail': (True, False), 'half of it in place': (True, False),
                          'the hosts file stays': (True, True), 'the list stays': (False, False),
                          'the steps fail and the list stays': (False, False)}, {k: dev for k, (_v, dev) in got.items()})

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
                          's29-refusal-silent': 's29.refused', 's29-invoice-trusted': 's29.refused.unpaid',
                          's29-done-elsewhere': 's29.once', 's29-notice-over-button': 's29.button_free'}, files)
        self.assertEqual((files, 13, ('12345', '12345000', '-12 345'), ('1500', '1500000', 15000000)),
                         (self.s29.FAULTS, len(set(self.s29.NAMED)), (self.s29.ASKED, self.s29.ASKED_MSAT, self.s29.ASKED_ROW),
                          (self.s29.WRONG_ASKED, self.s29.WRONG_ASKED_MSAT, self.s29.WRONG_MSAT)))


if __name__ == '__main__':
    unittest.main()
