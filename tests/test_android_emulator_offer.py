"""Platurum (BR-632, track emu-offer): the desktop cells of S25's harness parts — the CLN client of the stand
(contrib/platurum/emulator/emutest/cln.py) over a real unix socket, and S25's own readings (the seed guard of an offer
string, the normal form of an amount the probe read). Expected values are typed here by hand; no CLN runs here — the
emulator's `make smoke|prove ONLY=S25` measures CLN itself.
"""
import json
import os
import socket
import sys
import tempfile
import threading
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, 'contrib', 'platurum', 'emulator')
sys.path.insert(0, EMU)

from emutest import cln as clnmod  # noqa: E402
from emutest.device import HarnessError  # noqa: E402


class _Server:
    """a unix socket that answers ONE request with `chunks`, sent apart (CLN may split an answer), and keeps the request"""

    def __init__(self, path, chunks):
        self.path, self.chunks, self.got = path, chunks, None
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(path)
        self.sock.listen(1)
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        conn, _ = self.sock.accept()
        with conn:
            self.got = json.loads(conn.recv(65536).decode())
            for c in self.chunks:
                conn.sendall(c)
        self.sock.close()


def stand_dir(tmp, info):
    os.makedirs(os.path.join(tmp, 'cln', 'regtest'))
    with open(os.path.join(tmp, 'cln.json'), 'w') as f:
        json.dump(info, f)
    return tmp


class TestClnClient(unittest.TestCase):
    def call(self, chunks, method, **params):
        with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
            d = stand_dir(tmp, {'image': 'sha256:x', 'port': 9750, 'error': None})
            srv = _Server(os.path.join(d, clnmod.RPC_PATH), chunks)
            try:
                got = clnmod.Cln(d).call(method, timeout=5, **params)
            except HarnessError as e:
                got = f'HarnessError: {e}'
            srv.thread.join(5)
            return got, srv.got

    def test_an_answer_split_in_three_and_the_request_sent(self):
        body = b'{"jsonrpc": "2.0", "id": 1, "result": {"invoices": [{"status": "paid", "amount_received_msat": 10000000}]}}'
        got, req = self.call([body[:7], body[7:50], body[50:] + b'\n\n'], 'listinvoices', offer_id='ab')
        self.assertEqual(({'invoices': [{'status': 'paid', 'amount_received_msat': 10000000}]},
                          {'jsonrpc': '2.0', 'id': 1, 'method': 'listinvoices', 'params': {'offer_id': 'ab'}}),
                         (got, req))

    def test_clns_error_is_a_harness_error_with_its_message(self):
        got, _ = self.call([b'{"jsonrpc": "2.0", "id": 1, "error": {"code": -32602, "message": "Unknown offer"}}'],
                           'listinvoices', offer_id='ab')
        self.assertEqual('HarnessError: CLN listinvoices: Unknown offer', got)

    def test_a_cut_answer_is_a_harness_error(self):
        got, _ = self.call([b'{"jsonrpc": "2.0", "id": 1, "res'], 'getinfo')
        self.assertEqual('HarnessError: CLN getinfo: the connection closed before a whole answer', got)

    def test_a_stand_without_cln_names_why(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
            d = stand_dir(tmp, {'image': '', 'port': 9750, 'error': 'REF pins no CLN_IMAGE'})
            with self.assertRaises(HarnessError) as e:
                clnmod.Cln(d)
            os.remove(os.path.join(d, 'cln.json'))
            with self.assertRaises(HarnessError) as f:
                clnmod.Cln(d)
        self.assertEqual(('CLN is not in the stand: REF pins no CLN_IMAGE',
                          'the stand wrote no cln.json (a stand of before BR-632)'), (str(e.exception), str(f.exception)))

    def test_invoices_of_reads_both_forms_of_msat(self):
        c = clnmod.Cln.__new__(clnmod.Cln)
        c.call = lambda method, **p: {'invoices': [{'status': 'paid', 'amount_received_msat': '10001000msat'},
                                                   {'status': 'unpaid'}, {'status': 'paid', 'amount_received_msat': 2500000}]}
        self.assertEqual([('paid', 10_001_000), ('unpaid', None), ('paid', 2_500_000)], c.invoices_of('ab'))


def _s25():
    from emutest import runner
    return runner.load_scenario('S25')


class TestS25Readings(unittest.TestCase):
    def test_the_amount_as_a_person_reads_it(self):
        s25 = _s25()
        # the probe's plain text of «Amount to send»: U+00A0 between the groups, bidi isolates around the amount
        got = s25.norm('\u206610\u00a0000\u202fsat\u2069')
        self.assertEqual(('10 000 sat', '10 000 sat'), (got, s25.SHOWN_FIXED))

    def test_an_offer_string_with_a_seed_word_is_refused(self):
        s25 = _s25()
        ctx = types.SimpleNamespace(stand=types.SimpleNamespace(seed_words=['velvet', 'harbor', 'glimpse']))
        self.assertEqual({'lno1qgsq9velvet7xz': False, 'lno1qgsqvelvetx7': True, 'lno1harbor': False, 'lno1qz': True},
                         {t: s25.seed_free(ctx, t) for t in ('lno1qgsq9velvet7xz', 'lno1qgsqvelvetx7', 'lno1harbor',
                                                             'lno1qz')})

    def test_other_notices_skip_the_page_status_and_count_a_snackbar(self):
        """BR-656 (track pay-notice): the page's status (M3InfoText `offerStatus`, its text item under it) reads «Payment
        succeeded» twice in the tree and counts 0; a snackbar's text item elsewhere counts 1 (a tree written by hand, as
        the probe's: depth-first, `depth`)"""
        s25 = _s25()
        page = [{'depth': 0, 'name': ''},
                {'depth': 1, 'name': 'offerStatus', 'text': 'Payment succeeded'},
                {'depth': 2, 'name': '', 'text': 'Payment succeeded'},
                {'depth': 1, 'name': 'offerPay', 'text': 'Done'}]
        snack = [{'depth': 1, 'name': ''}, {'depth': 2, 'name': '', 'text': 'Payment succeeded'}]
        self.assertEqual((0, 1), (s25.other_notices(page), s25.other_notices(page + snack)))

    def test_the_faults_name_the_checks_of_the_scenario(self):
        s25 = _s25()
        with open(os.path.join(EMU, 'faults', 's25-total-plus-sat.json')) as f:
            own = json.load(f)
        self.assertEqual(({'s25-no-offer-page': 's25.window', 's25-outcome-silent': 's25.outcome',
                           's25-snackbar-on-page': 's25.one-notice',   # BR-656 (track pay-notice)
                           's25-total-plus-sat': 's25.cln.received', 's25-bip21-amount-sign': 's25.bip21'},
                          ('S25', 's25.cln.received'), 10_000_000, '2500'),
                         (s25.FAULTS, (own['scenario'], own['check']), s25.FIXED_MSAT, s25.URI_DIGITS))


if __name__ == '__main__':
    unittest.main()
