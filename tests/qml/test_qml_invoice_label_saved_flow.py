"""Platurum, track label-saved (BR-673; plan v2 D2 with edit E8, edits E9 / RE2): «Pay...» of the payment window saves an
invoice that can be saved (PaymentFlow.payOnchain's implicit save) WITHOUT keeping a label with it: both handlers call
saveInvoice(), never saveInvoiceWithLabel — the label the window holds goes to the transaction only (BR-654/657 rules
unchanged; acceptance 6: paying without «Save» is unchanged).

Behaviour: the scene of tests/qml/test_qml_send_outcome_flow.py (the REAL WalletMainView with the REAL PaymentFlow, whose
payOnchain makes the REAL ConfirmTxDialog; the payment page a stand-in that reuses _page()'s text cut of InvoicePage.qml —
the linter part of that file), its bases and step lists imported (never a Test class of it), its driver edited here by
guarded replacements (each old text found exactly once): the invoice handed to payOnchain can be saved, and its two save
slots append to the same recorded list as the finalizer's calls, so the order of the save and the signing is read.
- the wallet that signs alone (the window that shows the outcome, its sendRequested handler): «Pay...» → «Close»;
- a co-signer wallet and a watch-only wallet (the accepted handler): «Finalize...».
Expected values: the recorded lists written here by hand from the base cells' lists (['signAndSend', 'quiet'],
['sign'], ['saveOrShow']) with 'saveInvoice' before the signing call.
"""
import unittest

from .test_qml_send_outcome_flow import _NotAlone, _paid, _FINALIZE

_SAVABLE = (
    ("    canSave = pyqtProperty(bool, lambda self: False, constant=True)\n\n"
     "    @pyqtSlot(result=bool)\n    def saveInvoice(self):\n        return True\n",
     "    canSave = pyqtProperty(bool, lambda self: True, constant=True)\n\n"
     "    @pyqtSlot(result=bool)\n    def saveInvoice(self):\n"
     "        TxFinalizer.calls.append('saveInvoice')\n        return True\n\n"
     "    @pyqtSlot(str, result=bool)\n    def saveInvoiceWithLabel(self, label):\n"
     "        TxFinalizer.calls.append('saveInvoiceWithLabel:' + label)\n        return True\n"),
)
_COSIGNER = (("    def canSignWithoutCosigner(self):\n        return True\n",
              "    def canSignWithoutCosigner(self):\n        return False\n"),)
_WATCH_ONLY = (("    def isWatchOnly(self):\n        return False\n",
                "    def isWatchOnly(self):\n        return True\n"),)


class TestPaySavesWithoutALabelAlone(_NotAlone):
    EDIT = _SAVABLE
    STEPS = [['q', ['open']], ['q', ['openPage']]] + _paid(2)

    def test_send_requested_saves_with_save_invoice_before_sending(self):
        self.assertEqual(['saveInvoice', 'signAndSend', 'quiet'], self.r[13])


class TestPaySavesWithoutALabelCosigner(_NotAlone):
    EDIT = _COSIGNER + _SAVABLE
    STEPS = _FINALIZE

    def test_accepted_saves_with_save_invoice_before_signing(self):
        self.assertEqual(('Finalize...', ['saveInvoice', 'sign']), (self.r[4]['text'], self.r[8]))


class TestPaySavesWithoutALabelWatchOnly(_NotAlone):
    EDIT = _WATCH_ONLY + _SAVABLE
    STEPS = _FINALIZE

    def test_accepted_saves_with_save_invoice_before_saving_or_showing(self):
        self.assertEqual(('Finalize...', ['saveInvoice', 'saveOrShow']), (self.r[4]['text'], self.r[8]))


if __name__ == '__main__':
    unittest.main()
