"""Platurum, track offer-parity (BR-682, acceptance 1): a payment that fails around the moment its page is left is told
exactly once — on the page while the person can see it, else by the general dialog. The REAL OfferPayPage.qml over its REAL
object, its press ended through its session and the hub (payment_leaving_scene: the cases and the cells both payment pages
share; the scene and the stand-ins are test_offer_pay_real_page's). Expected values are literals written here by hand.

Of the offer page alone: its question about a direct connection stays open, unanswered, when another page covers it.
"""
import unittest

from . import test_offer_pay_real_page as page
from .payment_leaving_scene import CASES, LeavingCells, RUN, TAIL, scene

T_UNAVAILABLE = 'The recipient is unavailable right now or cannot receive this amount. Try again later.'

_PAGE = r'''
def opened():
    PARSER.offerResolved.emit(PaymentIdentifier(None, args['offers']['single']))


FAILURE = ('exc', RecipientUnavailable())
'''


class TestLeavingTheOfferPage(LeavingCells, unittest.TestCase):
    failure = T_UNAVAILABLE

    @classmethod
    def setUpClass(cls):
        cases = dict(CASES)
        cases['question, covered'] = RUN + ['asking', 'read', 'cover', ['wait', 600], 'read']
        spec = {'pay': 'offerPay', 'leave': 'offerCancel', 'status': 'offerStatus'}
        cls.r = page.run({'cases': cases, 'spec': spec}, scene=scene(page._SCENE),
                         tail=TAIL.replace('\nclass Missed', _PAGE + '\n\nclass Missed', 1))

    def test_a_question_under_another_page_stays_open(self):
        r = self.case('question, covered')
        self.assertEqual(([True, True], [], False),
                         ([x['object']['asking'] for x in r['reads']], r['calls'], r['gone']))
