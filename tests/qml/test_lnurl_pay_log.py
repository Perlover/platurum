"""Platurum, BR-592: the LNURL-pay window writes nothing of its own into the QML log while its amount is gone (null), and
«Pay...» follows the window's range for every amount as it did; a null amount never flips «Pay...» (the coordinator's
decision of 14.12: validity is judged on the amount «Pay...» sends, the last non-null one).

Behaviour: the whole chain of tests/qml/test_lnurl_amount.py (its driver and scene, changed here by text only): an
LNURL-pay request reaches the REAL QEInvoiceParser through fromResolvedPaymentIdentifier, which creates and opens the
REAL LnurlPayDialog as PaymentFlow does — alone (that file's «u1») and over a REAL InvoicePage whose field holds an
amount (that file's «l2»). In the window the amount field is cleared and typed again by key clicks (Ctrl+A, Backspace,
the digits: that file's type_into), once per amount of SWEEP; after each one the window's amount, `valid` and the
enabled state of «Pay...» are read; then the job's own amount is typed and «Pay...» is clicked, as in that file.
The amount goes null when another parse deletes the object the field holds (Config.unitsToSats deletes the object its
previous call returned): at every change of the field's amount the scene reads the window's `amountValid` (a handler
connected after the window was created, so after the window's own handler and binding ran) and, when the amount is null,
records the pair (amountValid at the last non-null amount, amountValid now). Over a page the window's amount is null
from its opening on (the page's parse), while the field shows the window's minimum.
Every QML message of the job that names LnurlPayDialog.qml is recorded (that file's filter: InvoicePage.qml too).
Expected values: literals by hand — the window's range is that file's R (100 to 100 000 sat): an amount inside it, its
ends included, enables «Pay...», any other does not; a null amount leaves amountValid as it was.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from . import test_lnurl_amount as amount

R = [100, 100_000]
# the amounts typed into the window in turn ('' = the field cleared) and what the window must say after each:
# (sats, valid, «Pay...» enabled)
SWEEP = ['', '99', '100', '7000', '100000', '100001', '0', '']
EXPECTED = [(0, False, False), (99, False, False), (100, True, True), (7_000, True, True), (100_000, True, True),
            (100_001, False, False), (0, False, False), (0, False, False)]

_SWEEP_STEP = '''    if job.get('dialogTyped'):
        type_into('dfield', job['dialogTyped'])
'''
_SWEEP_NEW = '''    if job.get('sweep'):   # BR-592: each amount typed afresh (cleared first), the window read after it
        r['sweep'] = []
        for t in job['sweep']:
            type_into('dfield', t)
            r['sweep'].append(json.loads(w.dialogState()))
''' + _SWEEP_STEP + '''    r['nullValid'] = json.loads(w.nullValid())
'''
_RECORDER = '''            dlg = dialogComponent.createObject(app, { invoiceParser: TheInvoice })
            _nullValid = []
            var amountField = fieldOf(dlg.contentItem), lastValid = dlg.amountValid
            amountField.textAsSatsChanged.connect(function() {   // BR-592: amountValid before and during a null amount
                if (amountField.textAsSats === null || amountField.textAsSats === undefined)
                    _nullValid.push([lastValid, dlg.amountValid])
                else
                    lastValid = dlg.amountValid
            })
'''
_READER = '''    property var _nullValid: []
    function nullValid() { return JSON.stringify(_nullValid) }
    function openedCount() { return _opened }'''


def _patched(text, pairs):
    for old, new in pairs:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


def _run(jobs, texts):
    driver = _patched(amount._DRIVER, ((_SWEEP_STEP, _SWEEP_NEW),))
    scene = _patched(amount._SCENE, (
        ('            dlg = dialogComponent.createObject(app, { invoiceParser: TheInvoice })\n', _RECORDER),
        ('    function openedCount() { return _opened }', _READER)))
    tmp = tempfile.mkdtemp(prefix='lnurl-pay-log-')
    try:
        a = dict(jobs=jobs, texts=texts, m3=amount.M3, scene=scene, tmp=tmp, seed=amount.SEED)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        try:
            proc = subprocess.run([sys.executable, '-c', driver, amount.ROOT, json.dumps(a)], capture_output=True,
                                  text=True, env=env, timeout=600, cwd=amount.ROOT)
        except subprocess.TimeoutExpired as e:
            err = e.stderr.decode(errors='replace') if isinstance(e.stderr, bytes) else (e.stderr or '')
            raise AssertionError('driver timed out: ' + err[-4000:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'driver failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-5000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: ' + out['error'] + '\n' + proc.stderr[-3000:])
    return out


def _texts():
    from ..explain_next_helpers import bolt11
    from electrum import constants
    saved = constants.net
    constants.BitcoinTestnet.set_as_network()
    try:
        return {'ln1': bolt11(amount_msat=None)}
    finally:
        constants.net = saved


JOBS = [
    # the window alone (that file's u1)
    dict(name='alone', page=False, range=R, sweep=SWEEP, dialogTyped='7000', reply='now'),
    # the window over a Lightning invoice's page, 50 000 typed there, its field keeping the focus (that file's l2)
    dict(name='over', text='ln1', typed='50000', focus=True, range=R, sweep=SWEEP, dialogTyped='7000', reply='now'),
]


class TestLnurlPayLog(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.out = _run(JOBS, _texts())
        print('LNURL_PAY_LOG', json.dumps(cls.out))

    def test_no_message_of_the_window(self):
        """opening the window (alone, over a page), clearing and typing its amount, paying: no message of the window"""
        self.assertEqual({'alone': [], 'over': []},
                         {j['name']: [m for m in self.out[j['name']]['messages'] if 'LnurlPayDialog.qml' in m]
                          for j in JOBS})

    def test_a_null_amount_flips_nothing(self):
        """every change that leaves the amount null finds amountValid as it was at the last non-null amount; the null
        state is reached in both jobs (the first value: is there any null at all)"""
        self.assertEqual({'alone': (True, []), 'over': (True, [])},
                         {j['name']: (len(self.out[j['name']]['nullValid']) > 0,
                                      [p for p in self.out[j['name']]['nullValid'] if p[0] != p[1]]) for j in JOBS})

    def test_opened_over_a_page_pay_follows_the_shown_amount(self):
        """over a page the window opens with its amount null (the page's parse) while the field shows the minimum,
        100 sat, inside the range: «Pay...» enabled"""
        d = self.out['over']['dialogOpened']
        self.assertEqual(('100', None, True, True), (d['fieldText'], d['sats'], d['valid'], d['payEnabled']))

    def test_pay_follows_the_range(self):
        for j in JOBS:
            with self.subTest(job=j['name']):
                got = [(d['sats'], d['valid'], d['payEnabled']) for d in self.out[j['name']]['sweep']]
                self.assertEqual(EXPECTED, got)

    def test_the_job_pays_its_amount(self):
        """the rest of the chain as before: 7 000 typed, «Pay...» enabled, the service asked for 7 000 sat (msat)"""
        self.assertEqual({'alone': (True, [7_000_000]), 'over': (True, [7_000_000])},
                         {j['name']: (self.out[j['name']]['dialogBeforePay']['payEnabled'], self.out[j['name']]['asked'])
                          for j in JOBS})


if __name__ == '__main__':
    unittest.main()
