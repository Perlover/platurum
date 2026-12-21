"""Platurum, track offer-parity (BR-682, acceptance 1): a payment that fails around the moment its page is left is told
exactly once — on the page while the person can see it, else by the general dialog. The REAL LnurlPayPage.qml over its REAL
object, its press ended through its session and the hub (payment_leaving_scene: the cases and the cells both payment pages
share; the scene and the stand-ins are test_lnurl_pay_real_page's). Expected values are literals written here by hand.
"""
import unittest

from . import test_lnurl_pay_real_page as page
from .payment_leaving_scene import CASES, LeavingCells, T_FAILED, TAIL, scene

_PAGE = r'''
def opened():
    PARSER.lnurlPayResolved.emit(request(args['requests']['idn']))


FAILURE = ('refused', 'nope (cell)')
'''


class TestLeavingTheLnurlPage(LeavingCells, unittest.TestCase):
    failure = T_FAILED

    @classmethod
    def setUpClass(cls):
        spec = {'pay': 'lnurlPay', 'leave': 'lnurlCancel', 'status': 'lnurlStatus'}
        cls.r = page.run({'cases': CASES, 'spec': spec}, scene=scene(page._SCENE),
                         tail=TAIL.replace('\nclass Missed', _PAGE + '\n\nclass Missed', 1))
