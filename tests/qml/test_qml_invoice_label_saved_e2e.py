"""Platurum, track label-saved (BR-673; plan v2 F13 / RE2): the owner's path at the unit tier, with no stand-in between
the page and the wallet — the REAL InvoicePage over the REAL QEInvoiceParser and a REAL wallet (the driver of
tests/qml/test_invoice_retry_amount.py, imported, and edited here by guarded replacements: each old text found exactly
once; its own runner takes the edited copies). `bitcoin:<address>` without an amount → the page in amount editing → an
amount typed into the sat field and a label typed into «Label (optional)» (key clicks: digits only) → a real click on
«Save» → the label kept under the invoice's key → the page closed, the saved invoice opened as PaymentFlow.openInvoice
opens it (a REAL base QEInvoice, its key set) on a new REAL InvoicePage: no amount editing (the invoice has its amount),
the field shown with the label, the page's labelFieldShown and takeLabel() the label.
Expected values: literals written here (the label, the amount typed in sat).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from .test_invoice_retry_amount import _DRIVER, _SCENE, _texts, SEED, M3, ROOT

LABEL = '7305'

_DRIVER_EDITS = (
    ("        elif kind == 'state':\n            r['steps'].append([kind, state()])\n",
     "        elif kind == 'typeLabel':\n"
     "            type_into('invoiceLabelField', step[1])\n"
     "            r['steps'].append([kind, json.loads(w.labelState())])\n"
     "        elif kind == 'store':\n"
     "            r['steps'].append([kind, invoice.key, dict(wallet._invoice_labels)])\n"
     "        elif kind == 'reopen':\n"
     "            w.hidePage()\n"
     "            settle(0.2)\n"
     "            from PyQt6.QtCore import QCoreApplication, QEvent\n"
     "            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)\n"
     "            opened = QEInvoice()\n"
     "            opened.wallet = qw\n"
     "            opened.key = invoice.key\n"
     "            OPENED.append(opened)\n"
     "            w.showPageFor(opened)\n"
     "            settle(0.6)\n"
     "            r['steps'].append([kind, json.loads(w.labelState())])\n"
     "        elif kind == 'state':\n            r['steps'].append([kind, state()])\n"),
    ("out = {}\nfor job in args['jobs']:\n", "OPENED = []\nout = {}\nfor job in args['jobs']:\n"),
)

_SCENE_EDITS = (
    ("    function hidePage() {\n",
     "    function showPageFor(inv) {\n"
     "        page = pageComponent.createObject(app.contentItem, { invoice: inv, flow: flowStub, width: 360, height: 800 })\n"
     "    }\n"
     "    function labelState() {\n"
     "        var lf = named('invoiceLabelField')\n"
     "        var shownAll = function(it) { for (; it; it = it.parent) if (!it.visible) return false; return true }\n"
     "        return JSON.stringify({ editmode: page._editmode, shown: lf ? shownAll(lf) : null, text: lf ? lf.text : null,\n"
     "                                pageShown: page.labelFieldShown, taken: page.takeLabel() })\n"
     "    }\n"
     "    function hidePage() {\n"),
)


def _edited(text, edits):
    for old, new in edits:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


def _run(jobs, texts):
    driver, scene = _edited(_DRIVER, _DRIVER_EDITS), _edited(_SCENE, _SCENE_EDITS)
    tmp = tempfile.mkdtemp(prefix='invoice-label-saved-')
    try:
        a = dict(jobs=jobs, texts=texts, m3=M3, scene=scene, tmp=tmp, seed=SEED, language=None)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', driver, ROOT, json.dumps(a)], capture_output=True, text=True,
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


class TestSaveThenOpenFromTheList(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        jobs = [dict(name='u1', text='addr', steps=[['type', '50000'], ['typeLabel', LABEL], ['clickSave'],
                                                     ['store'], ['reopen']])]
        cls.out = _run(jobs, _texts())
        print('LABEL-SAVED-E2E', json.dumps(cls.out['u1']))

    def test_u1_typed_saved_and_back_on_the_reopened_page(self):
        typed, save, store, reopen = self.out['u1']['steps'][1:]
        self.assertEqual({'editmode': True, 'shown': True, 'text': LABEL, 'pageShown': True, 'taken': LABEL}, typed[1])
        self.assertEqual(50_000_000, save[1])                       # the amount saved with the invoice (msat)
        self.assertEqual({store[1]: LABEL}, store[2])
        self.assertEqual({'editmode': False, 'shown': True, 'text': LABEL, 'pageShown': True, 'taken': LABEL},
                         reopen[1])

    def test_u1_no_python_error(self):
        self.assertEqual([], self.out['pythonErrors'])


if __name__ == '__main__':
    unittest.main()
