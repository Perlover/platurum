"""Platurum, track receive-parts (BR-290, plan v1 D5 + check E5, E7): the request page's line under the details (Q3).

Behaviour: the REAL ReceivePage over a REAL QERequestDetails and QEWallet on a real wallet with Lightning (offscreen Qt
in a subprocess, the app's Material style; the driver and the stand-ins of tests/qml/test_lnurl_success_scenes.py, its
own jobs after them, as tests/qml/test_qml_expiry_row.py does). The wallet has no channels: what the channels take is set
at the core's boundary — LNWallet.can_receive_breakdown (the snapshot QEWallet draws X and M from),
num_sats_can_receive, can_receive_in_parts_sat (the page's invoice gate) and receive_requires_jit_channel — to the
job's literals; the request, its invoice, the gate, the page and its line are the real code.

- a request WITHOUT amount, invoice shown: «Can receive at most N in one payment», N = X;
- an amount above X up to M, invoice shown: «This amount arrives only in parts: …» (the coordinator's E5 wording);
- an amount up to X: no line; above M without a provider: no invoice, no line;
- check E7: above M WITH a zero-conf provider the page shows a just-in-time invoice and NO parts line; without amount
  and X = 0 (no invoice) no «at most 0 sat» line; an ON-CHAIN request (no invoice) of a wallet whose channels take X
  and M — no line, with or without amount; a Lightning request already PAID when the page opens — its invoice, no line.
Expected values: the literals of the jobs and the English sentences of plan v1 D5 / check E5.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from .test_lnurl_success_scenes import _COMMON, _DRIVER, M3, ROOT, SEED

_MARK = 'out = {}\nsettle(0.5)\n'
assert _DRIVER.count(_MARK) == 1, 'the driver of test_lnurl_success_scenes changed: its setup no longer ends here'

_TAIL = r'''
out = {'jobs': []}
from unittest import mock
from decimal import Decimal
from PyQt6.QtCore import QCoreApplication, QEvent
from electrum.lnworker import CanReceiveBreakdown
from electrum.invoices import PR_PAID
from electrum.gui.qml.qerequestdetails import QERequestDetails
qmlRegisterType(QERequestDetails, 'org.electrum', 1, 0, 'RequestDetails')
lnworker = wallet.lnworker
LN = type(lnworker)
wallet.config.ZEROCONF_TRUSTED_NODE = lnworker.node_keypair.pubkey.hex() + '@127.0.0.1:9735'
for job in args['jobs']:
    x, m, jit = job['x'], job['m'], job.get('jit', False)
    bd = CanReceiveBreakdown(rows=(), total=Decimal(x), largest=None, backups=0, parts_sat=m)
    patches = [mock.patch.object(LN, 'can_receive_breakdown', lambda self, deltas=None: bd),
               mock.patch.object(LN, 'num_sats_can_receive', lambda self, deltas=None: Decimal(x)),
               mock.patch.object(LN, 'can_receive_in_parts_sat', lambda self: m),
               mock.patch.object(LN, 'receive_requires_jit_channel',
                                 lambda self, amount_msat: bool(jit and amount_msat and amount_msat // 1000 > m))]
    for p in patches:
        p.start()
    qw._balance_changed()
    # check E7 (review round 1, F1): an ON-CHAIN request (made with an address, so no payment hash and no invoice)
    address = wallet.get_unused_address() if job.get('onchain') else None
    assert address or not job.get('onchain'), 'no unused address for an on-chain request'
    key = wallet.create_request(job['amount'], 'parts', 3600, address)
    if job.get('paid'):
        # a request already PAID when the page opens (the page records the status it opens with: _paid)
        paid = mock.patch.object(type(wallet), 'get_invoice_status', lambda self, invoice: PR_PAID)
        paid.start()
        patches.append(paid)
    err = w.showRequest(key)
    settle(0.8)
    r = dict(name=job['name'], err=err, page=json.loads(w.note()))
    w.hidePage()
    settle(0.2)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    settle(0.1)
    for p in patches:
        p.stop()
    out['jobs'].append(r)
loop.call_soon_threadsafe(stop_loop.set_result, 1)
out['pythonErrors'] = python_errors
out['qmlMessages'] = [m for m in qml_messages if 'pipewire' not in m][:40]
print('JSON ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
'''

DRIVER = _DRIVER[:_DRIVER.index(_MARK)] + _TAIL

_SCENE = r'''
ApplicationWindow {
    id: app
    width: 360
    height: 800
    visible: true
    color: m3.surface
''' + _COMMON + r'''
    property var stack: ({ currentItem: null })
    property Item page: null
    function show(file, props) {
        var c = Qt.createComponent(file)
        if (c.status !== Component.Ready)
            return c.errorString()
        page = c.createObject(app.contentItem, props)
        return page ? '' : 'no page'
    }
    function showRequest(key) { return show('ReceivePage.qml', { key: key, width: 360, height: 776 }) }
    function hidePage() { page.destroy(); page = null; return 'null' }
    function findNamed(item, name) {
        if (!item) return null
        if (item.objectName === name) return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) { var f = findNamed(kids[i], name); if (f) return f }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0) return findNamed(item.contentItem, name)
        return null
    }
    function shownUp(it) { for (var p = it; p; p = p.parent) if (!p.visible) return false; return true }
    function note() {
        var n = findNamed(page, 'receiveLimitNote')
        return JSON.stringify({ found: !!n, shown: n ? shownUp(n) : false,
                                text: n ? ('' + n.text).replace(/&nbsp;/g, ' ').replace(/<[^>]*>/g, '') : '',
                                invoice: page._bolt11 !== '' })
    }
}
'''

AT_MOST = 'Can receive at most # in one payment'
PARTS = 'This amount arrives only in parts: the sender’s wallet must split the payment, and not every wallet manages it.'


def _run(jobs):
    tmp = tempfile.mkdtemp(prefix='receive-parts-page-')
    try:
        a = dict(mode='invoice', jobs=jobs, m3=M3, scene=_SCENE, tmp=tmp, seed=SEED, setting=100)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', DRIVER, ROOT, json.dumps(a)], capture_output=True, text=True,
                              env=env, timeout=600, cwd=ROOT)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-5000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'] + '\n' + proc.stderr[-3000:])
    return out


class TestRequestPageLine(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # the owner's shape: X 600 000, M 1 047 675 (78 x 1 343 174 // 100, the owner's share of 09.12 ~18:55)
        jobs = [dict(name='no amount', x=600_000, m=1_047_675, amount=0),
                dict(name='in parts', x=600_000, m=1_047_675, amount=900_000),
                dict(name='at M', x=600_000, m=1_047_675, amount=1_047_675),
                dict(name='one payment', x=600_000, m=1_047_675, amount=600_000),
                dict(name='above M', x=600_000, m=1_047_675, amount=1_300_000),
                dict(name='above M, provider', x=600_000, m=1_047_675, amount=1_300_000, jit=True),
                dict(name='no amount, nothing to receive', x=0, m=0, amount=0),
                dict(name='one channel, no amount', x=600_000, m=600_000, amount=0),
                # check E7 (review round 1, F1): an on-chain request of a wallet whose channels take X / M (no invoice)
                dict(name='on-chain, no amount', x=600_000, m=1_047_675, amount=0, onchain=True),
                dict(name='on-chain, in parts', x=600_000, m=1_047_675, amount=900_000, onchain=True),
                # ... and a Lightning request already paid when the page opens (its invoice shown, the request paid)
                dict(name='paid, in parts', x=600_000, m=1_047_675, amount=900_000, paid=True),
                dict(name='paid, no amount', x=600_000, m=1_047_675, amount=0, paid=True)]
        cls.out = _run(jobs)
        cls.j = {j['name']: j['page'] for j in cls.out['jobs']}
        print('RECEIVE-PARTS PAGE', json.dumps(cls.out))

    def test_no_errors(self):
        self.assertEqual(([], []), (self.out['pythonErrors'], self.out['qmlMessages']))
        self.assertEqual([''] * 12, [j['err'] for j in self.out['jobs']])

    def line(self, name):
        p = self.j[name]
        return (p['invoice'], p['shown'], re.sub(r'\d[\d\s]*\d\s*sat', '#', p['text']), re.sub(r'\D', '', p['text']))

    def test_q3_no_amount_says_one_payment(self):
        self.assertEqual((True, True, AT_MOST, '600000'), self.line('no amount'))
        self.assertEqual((True, True, AT_MOST, '600000'), self.line('one channel, no amount'))

    def test_q3_above_x_up_to_m_warns(self):
        self.assertEqual((True, True, PARTS, ''), self.line('in parts'))
        self.assertEqual((True, True, PARTS, ''), self.line('at M'))

    def test_q3_no_line_up_to_x_or_without_invoice(self):
        self.assertEqual((True, False, '', ''), self.line('one payment'))
        self.assertEqual((False, False, '', ''), self.line('above M'))
        self.assertEqual((False, False, '', ''), self.line('no amount, nothing to receive'))

    def test_q3_e7_a_just_in_time_invoice_above_m_gets_no_parts_line(self):
        self.assertEqual((True, False, '', ''), self.line('above M, provider'))

    def test_q3_e7_no_line_beside_an_on_chain_request(self):
        """the line only while the Lightning invoice is shown: an on-chain request has none (no «at most» beside its
        address, no parts warning for an amount above X)"""
        self.assertEqual([(False, False, '', '')] * 2,
                         [self.line('on-chain, no amount'), self.line('on-chain, in parts')])

    def test_q3_e7_no_line_once_paid(self):
        """the line only while the request is unpaid: a paid request shows its invoice and no line"""
        self.assertEqual([(True, False, '', '')] * 2, [self.line('paid, in parts'), self.line('paid, no amount')])
