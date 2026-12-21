"""Platurum, track offer-parity (BR-682, acceptance 1 and 4; review F1): the page of a payment is covered by another page, or
left, while its authentication is still open. Covered is not left: the confirmed payment starts and its failure is told on
the page. Left: nothing starts. Both REAL payment pages over their REAL objects (payment_leaving_scene); the authentication
is answered by the case's `confirm`, not at once. Expected values are literals written here by hand.
"""
import unittest
from unittest import mock

from . import test_lnurl_pay_leaving as lnurl_leaving
from . import test_lnurl_pay_real_page as lnurl
from . import test_offer_pay_leaving as offer_leaving
from . import test_offer_pay_real_page as offer
from .payment_leaving_scene import T_FAILED, TAIL, scene

ASK = ['open', 'tapPay', 'read']
CASES = {
    'covered, confirmed, back': ASK + ['cover', ['wait', 600], 'confirm', 'read', 'pop', ['wait', 600], 'fail', 'read'],
    'covered, back, confirmed': ASK + ['cover', ['wait', 600], 'pop', ['wait', 600], 'confirm', 'read', 'fail', 'read'],
    'covered, back, pay later': ['open', 'cover', ['wait', 600], 'pop', ['wait', 600], 'tapPay', 'read', 'confirm', 'read', 'fail', 'read'],
    'left, confirmed during the exit': ASK + ['pop', ['moving', 50], 'confirm', 'read'],
    'left, confirmed after': ASK + ['pop', ['wait', 600], 'confirm', 'read'],
}


def tail(page_code):
    """TAIL with two operations more: `tapPay` (the button, the authentication stays open) and `confirm` (it is answered)"""
    t = TAIL.replace('\nclass Missed', page_code + '\n\nclass Missed', 1)
    t = t.replace("        elif name == 'pay':", """        elif name == 'tapPay':
            w.click(spec['pay'])
            spin(50)
        elif name == 'confirm':
            confirm()
            spin(20)
            try:
                session = page._session
            except RuntimeError:
                session = None
        elif name == 'pay':""", 1)
    # a press that never started has nothing to end: the case goes on and the assertion tells it
    t = t.replace("            session._finish(FAILURE)\n        elif name == 'paid'", "            if session is not None:\n                session._finish(FAILURE)\n        elif name == 'paid'", 1)
    t = t.replace("    return {'reads': reads,", "    return {'started': session is not None, 'reads': reads,", 1)
    return t


class Cells:
    """the cells of both pages; a subclass gives `r` (the cases played), `failure` (the text of its press's failure)"""
    r = None
    failure = None

    def test_covered_is_not_left_while_the_authentication_is_open(self):
        for name in ('covered, confirmed, back', 'covered, back, confirmed', 'covered, back, pay later'):
            with self.subTest(name):
                r = self.r[name]
                self.assertNotIn('missed', r)
                self.assertEqual(['auth', 'requesting', 'done'], [x['object']['state'] for x in r['reads']])
                self.assertEqual((True, [], [True, self.failure], [], False),
                                 (r['started'], r['dialogs'], r['status'], r['calls'], r['gone']))

    def test_left_then_confirmed_starts_nothing(self):
        r = self.r['left, confirmed during the exit']
        self.assertNotIn('missed', r)
        self.assertEqual((False, [], 'edit'), (r['started'], r['dialogs'], r['reads'][-1]['object']['state']))
        r = self.r['left, confirmed after']
        self.assertEqual((False, []), (r['started'], r['dialogs']))


class TestOfferPageInAuth(Cells, unittest.TestCase):
    failure = offer_leaving.T_UNAVAILABLE

    @classmethod
    def setUpClass(cls):
        old, new = offer._WALLET
        # the stand-in wallet of the offer page keeps the press instead of confirming it at once
        a = "        session = view.make_session()\n        PRESSES.append(None if session is None else [session.amount_msat, session.quantity, session.payer_note])\n        LINKS.append(view._link)\n"
        assert new.count(a) == 1
        new = new.replace(a, "        PENDING.append(view)\n", 1)
        code = offer_leaving._PAGE + """

def confirm():   # QEWallet.pay_bolt12_offer after the authentication
    try:
        PENDING.pop().make_session()
    except RuntimeError:
        pass
"""
        spec = {'pay': 'offerPay', 'leave': 'offerCancel', 'status': 'offerStatus'}
        with mock.patch.object(offer, '_WALLET', (old, new)), \
                mock.patch.object(offer, '_REAL', offer._REAL + 'PENDING = []\n'):
            cls.r = offer.run({'cases': CASES, 'spec': spec}, scene=scene(offer._SCENE), tail=tail(code))


class TestLnurlPageInAuth(Cells, unittest.TestCase):
    failure = T_FAILED

    @classmethod
    def setUpClass(cls):
        # the scene keeps the request instead of answering it at once
        a = "        Qt.callLater(function() { standInParser.authAnswered(); obj.authProceed() })\n"
        qml = scene(lnurl._SCENE)
        assert qml.count(a) == 1
        qml = qml.replace(a, "        app._asked = obj\n", 1).replace(
            "    function busy()", "    property var _asked: null\n    function confirmAuth() { if (_asked) _asked.authProceed() }\n    function busy()", 1)
        code = lnurl_leaving._PAGE + "\n\ndef confirm():\n    w.confirmAuth()\n"
        spec = {'pay': 'lnurlPay', 'leave': 'lnurlCancel', 'status': 'lnurlStatus'}
        cls.r = lnurl.run({'cases': CASES, 'spec': spec}, scene=qml, tail=tail(code))
