"""Platurum, track invoice-test-label (BR-352, BR-353): the expiry row of the invoice page and of the request page.

Behaviour (the REAL InvoicePage and ReceivePage over a REAL QEInvoice / QERequestDetails and QEWallet on a real wallet
with Lightning, offscreen Qt in a subprocess, the app's Material style; the driver and the stand-ins of
tests/qml/test_lnurl_success_scenes.py, its own jobs after them):
- TestInvoiceRow (BR-352, BR-353): a Lightning invoice made at a fixed time T (BOLT-11 date) shown unpaid has the row
  «Expires» with the local date and time of T + expiry written as the History tab writes an older date; paid ON the
  page (the core's own calls on its loop thread) the row is gone; an invoice expired before it was opened has the row
  «Expired» with its date.
- TestRequestRow (BR-352, BR-353): a Lightning request made at T (the core's clock held at T while it is made) — the
  same row unpaid, gone once the core marks it paid while the page is shown; expired: «Expired» with its date; a
  request that never expires: «Expires» «Never», gone once paid; a request paid on the page that the core marks unpaid
  again (set_request_status: the core's request_status, as when a payment is undone) has the row «Expires» back.
- every job runs with the process locale the app sets (en_GB, electrum/gui/qml/__init__.py) and with ru_RU and ar_EG
  as the process locale: the date is the same text (BR-353: one rule for every language, no process locale).
- the time zone of the scene is UTC+05:45 (TZ given to the subprocess): the date is local time, not UTC.
Expected values: literals computed outside the code under test — T = 1764000000 and T + 3600, T + 300000000 written
with `TZ='<+0545>-5:45' date -d @<t> '+%F %R'` (GNU date): 2025-11-24 22:45 and 2035-05-29 03:05; the English labels.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from .test_lnurl_success_scenes import _COMMON, _DRIVER, M3, ROOT, SEED

T = 1764000000
LONG = 300000000         # an expiry that ends after the run (T + LONG is before 2038: a 32-bit date, ReceivePage)
HOUR = 3600
TZ = '<+0545>-5:45'      # POSIX: UTC+05:45, no time zone database needed
LOCALES = ('en_GB', 'ru_RU', 'ar_EG')

_MARK = 'out = {}\nsettle(0.5)\n'
assert _DRIVER.count(_MARK) == 1, 'the driver of test_lnurl_success_scenes changed: its setup no longer ends here'

_TAIL = r'''
out = {'jobs': []}
from PyQt6.QtCore import QLocale, QCoreApplication, QEvent
from unittest import mock
from decimal import Decimal
from electrum.bolt11 import BOLT11Addr, encode_bolt11_invoice
from electrum.bitcoin import COIN
from electrum.crypto import sha256
from electrum.invoices import Invoice, BaseInvoice, PR_PAID, PR_UNPAID
from electrum.lnutil import LnFeatures, SENT
from electrum.lnworker import PaymentInfo
from electrum.gui.qml.qerequestdetails import QERequestDetails
qmlRegisterType(QERequestDetails, 'org.electrum', 1, 0, 'RequestDetails')   # (the page is compiled only when shown)
lnworker = wallet.lnworker
def on_loop(fn):
    async def run():
        fn()
    asyncio.run_coroutine_threadsafe(run(), loop).result(timeout=30)
for job in args['jobs']:
    QLocale.setDefault(QLocale(job['locale']))
    if job['page'] == 'invoice':
        preimage = os.urandom(32)
        tags = [('d', 'expiry row'), ('c', 144), ('x', job['exp']),
                ('9', LnFeatures.VAR_ONION_REQ | LnFeatures.PAYMENT_SECRET_REQ)]
        lnaddr = BOLT11Addr(paymenthash=sha256(preimage), amount=Decimal(21_000_000) / (COIN * 1000), tags=tags,
                            date=job['t'], payment_secret=os.urandom(32))
        inv = Invoice.from_bech32(encode_bolt11_invoice(lnaddr, os.urandom(32)))
        key = inv.get_id()
        wallet.save_invoice(inv)
        lnworker.save_payment_info(PaymentInfo(payment_hash=bytes.fromhex(key), amount_msat=inv.get_amount_msat(),
                                               direction=SENT, status=PR_UNPAID, min_final_cltv_delta=144,
                                               expiry_delay=job['exp'], invoice_features=LnFeatures(0)))
        the_invoice.key = key
        err = w.showInvoice()
        def pay():
            lnworker.save_preimage(bytes.fromhex(key), preimage)
            lnworker.set_invoice_status(key, PR_PAID)
            util.trigger_callback('payment_succeeded', wallet, key)
        unpay = None   # (no revert on the invoice page: its _paid is a binding on the status)
    else:
        with mock.patch.object(BaseInvoice, '_get_cur_time', staticmethod(lambda: job['t'])):
            key = wallet.create_request(21_000, 'expiry row', job['exp'], None)
        err = w.showRequest(key)
        def pay():
            lnworker.set_request_status(bytes.fromhex(key), PR_PAID)
        def unpay():
            lnworker.set_request_status(bytes.fromhex(key), PR_UNPAID)
    settle(0.8)
    r = dict(name=job['name'], locale=job['locale'], err=err, before=json.loads(w.rows()))
    if job.get('pay'):
        on_loop(pay)
        settle(1.0)
        r['after'] = json.loads(w.rows())
    if job.get('unpay'):
        on_loop(unpay)
        settle(1.0)
        r['again'] = json.loads(w.rows())
    w.hidePage()
    settle(0.2)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    settle(0.1)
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
    function showInvoice() { return show('InvoicePage.qml', { invoice: TheInvoice, width: 360, height: 776 }) }
    function showRequest(key) { return show('ReceivePage.qml', { key: key, width: 360, height: 776 }) }
    function hidePage() { page.destroy(); page = null; return 'null' }
    function rows() {
        // the expiry rows of the page: InfoItem (headline / supporting) on the invoice page, M3DetailRow (label / text)
        // on the request page; [title, value, shown] for each, shown or not
        var out = [], stack = [page]
        while (stack.length) {
            var it = stack.pop()
            var title = it.headline !== undefined ? it.headline : it.label
            if ((title === 'Expires' || title === 'Expired') && (it.supporting !== undefined || it.text !== undefined))
                out.push([title, '' + (it.supporting !== undefined ? it.supporting : it.text), shown(it)])
            var kids = it.children || []
            for (var i = 0; i < kids.length; i++) stack.push(kids[i])
            if (it.contentItem && it.contentItem !== it && kids.indexOf(it.contentItem) < 0) stack.push(it.contentItem)
        }
        return JSON.stringify(out)
    }
}
'''


def _run(jobs):
    tmp = tempfile.mkdtemp(prefix='expiry-row-')
    try:
        a = dict(mode='invoice', jobs=jobs, m3=M3, scene=_SCENE, tmp=tmp, seed=SEED, setting=100)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material', TZ=TZ)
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


def _jobs(page, cases):
    return [dict(page=page, locale=loc, **case) for case in cases for loc in LOCALES]


def _shown(rows):
    return [r[:2] for r in rows if r[2]]


class _Rows:
    """the scene and checks of both pages (a mixin: not collected on its own)"""
    page = None
    cases = ()

    @classmethod
    def setUpClass(cls):
        cls.out = _run(_jobs(cls.page, cls.cases))
        cls.j = {(j['name'], j['locale']): j for j in cls.out['jobs']}

    def test_no_errors(self):
        self.assertEqual(([], [], [''] * len(self.out['jobs'])),
                         (self.out['pythonErrors'], self.out['qmlMessages'], [j['err'] for j in self.out['jobs']]))

    def assertRows(self, name, key, want):
        """the shown expiry rows of job `name` at `key` ('before' / 'after') are `want`, in every locale"""
        got = {loc: _shown(self.j[(name, loc)][key]) for loc in LOCALES}
        self.assertEqual({loc: want for loc in LOCALES}, got)


class TestInvoiceRow(_Rows, unittest.TestCase):
    page = 'invoice'
    cases = (dict(name='unpaid, then paid', t=T, exp=LONG, pay=True),
             dict(name='expired', t=T, exp=HOUR))

    def test_unpaid_shows_the_local_iso_date(self):
        self.assertRows('unpaid, then paid', 'before', [['Expires', '2035-05-29 03:05']])

    def test_paid_on_the_page_shows_no_row(self):
        # BR-352: the row is still in the page (the same InfoItem, hidden), not shown
        self.assertRows('unpaid, then paid', 'after', [])
        self.assertEqual([1] * len(LOCALES), [len(self.j[('unpaid, then paid', loc)]['after']) for loc in LOCALES])

    def test_expired_shows_expired_and_its_date(self):
        self.assertRows('expired', 'before', [['Expired', '2025-11-24 22:45']])


class TestRequestRow(_Rows, unittest.TestCase):
    page = 'request'
    cases = (dict(name='unpaid, then paid', t=T, exp=LONG, pay=True),
             dict(name='expired', t=T, exp=HOUR),
             dict(name='never, then paid', t=T, exp=0, pay=True),
             dict(name='paid, then unpaid again', t=T, exp=LONG, pay=True, unpay=True))

    def test_unpaid_shows_the_local_iso_date(self):
        self.assertRows('unpaid, then paid', 'before', [['Expires', '2035-05-29 03:05']])

    def test_paid_on_the_page_shows_no_row(self):
        self.assertRows('unpaid, then paid', 'after', [])
        self.assertRows('never, then paid', 'after', [])

    def test_expired_shows_expired_and_its_date(self):
        self.assertRows('expired', 'before', [['Expired', '2025-11-24 22:45']])

    def test_never_shows_never(self):
        self.assertRows('never, then paid', 'before', [['Expires', 'Never']])

    def test_unpaid_again_shows_the_row_again(self):
        # BR-352 the other way: a request shown paid that goes back to unpaid while the page is shown (its payment
        # undone, the core's request_status) shows «Expires» again; the rows unpaid, paid, unpaid again
        want = [[['Expires', '2035-05-29 03:05']], [], [['Expires', '2035-05-29 03:05']]]
        got = {loc: [_shown(self.j[('paid, then unpaid again', loc)][key]) for key in ('before', 'after', 'again')]
               for loc in LOCALES}
        self.assertEqual({loc: want for loc in LOCALES}, got)


if __name__ == '__main__':
    unittest.main()
