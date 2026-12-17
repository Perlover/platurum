"""Platurum, track upstream-490 (BR-639; plan v1 D7, check edit E8): the wallet DB upgrade 74 -> 75 of upstream 4.9.0
(#11372) deletes stored invoices and requests whose `time` or `exp` is out of [0, 2**35 - 1] and Lightning invoices
that do not decode — with Platurum's rule for BOLT12 (`lni...`) invoices: checked by the BOLT12 decoder the loader
uses, kept when they decode, deleted when they do not, whatever the decoder raises.

C2 — the boundaries, each entry made by hand in a seed-74 file (the shape of tests/test_storage_upgrade.py's own
cells), the expected survivors written by hand:
- `exp` = 2**35 - 1 = 34359738367 kept; 2**35 = 34359738368 deleted; `time` = -1 deleted; `time` = 0 kept;
- a valid BOLT12 invoice (the CLN vector of tests/test_bolt12.py) kept; the same invoice cut 30 bytes short (a TLV that
  runs past the end: the decoder's error is not a ValueError — asserted first) deleted; a valid BOLT11 invoice
  (tests/test_storage_upgrade.py's `good`) kept;
- keys outside the two dicts untouched (a Platurum key, byte for byte).
"""
import json

from electrum.bolt12 import BOLT12Invoice
from electrum.wallet_db import WalletDB, FINAL_SEED_VERSION

from . import ElectrumTestCase

LNI = ('lni1qqzdatd7auzqwqgzqvzq2ps8pqqszzsnw3jhxazlv4hxxmmyv40kjmnkda5kxegkyypwa3eyt44h6txtxquqh7lz5djge4afgfjn7k4rgrku'
       'ag0jsd5xvx2cyypwa3eyt44h6txtxquqh7lz5djge4afgfjn7k4rgrkuag0jsd5xvxdqdvpwa3eyt44h6txtxquqh7lz5djge4afgfjn7k4rgrku'
       'ag0jsd5xvxgzamrjghtt05kvkvpcp0a79gmy3nt6jsn98ad2xs8de6sl9qmgvcvszqhwcuj966ma9n9nqwqtl032xeyv6755yeflt235pmww58e'
       'gx6rxryqq2vfjxv6rtgsaqqqqqeqqqqp7sqxgqqqqqqqqqqqqzqqqqqqqqr6zgqqqzq9yq35cmzpm5cppcg9gyr9tzrp2zpr86lwy2y4fzpfsa'
       'u6azq5xv2m9ez3sv4sndlu403jcn2sz2gytqggzamrjghtt05kvkvpcp0a79gmy3nt6jsn98ad2xs8de6sl9qmgvcvlqsq2smesfhwpr27j0kp'
       'gk7prlvewkk639e2c080wyc43epy04hegwgv8kwm04v8ey9t6lxkp5rv65dz9w0xly26mu8rl42hheq0h98y0z')
# LNI's 398 bytes cut to 368 (inside the signature TLV), re-encoded by hand (no checksum in BOLT12's bech32)
LNI_CUT = ('lni1qqzdatd7auzqwqgzqvzq2ps8pqqszzsnw3jhxazlv4hxxmmyv40kjmnkda5kxegkyypwa3eyt44h6txtxquqh7lz5djge4afgfjn7k4rg'
           'rkuag0jsd5xvx2cyypwa3eyt44h6txtxquqh7lz5djge4afgfjn7k4rgrkuag0jsd5xvxdqdvpwa3eyt44h6txtxquqh7lz5djge4afgfjn7k'
           '4rgrkuag0jsd5xvxgzamrjghtt05kvkvpcp0a79gmy3nt6jsn98ad2xs8de6sl9qmgvcvszqhwcuj966ma9n9nqwqtl032xeyv6755yeflt23'
           '5pmww58egx6rxryqq2vfjxv6rtgsaqqqqqeqqqqp7sqxgqqqqqqqqqqqqzqqqqqqqqr6zgqqqzq9yq35cmzpm5cppcg9gyr9tzrp2zpr86lwy'
           '2y4fzpfsau6azq5xv2m9ez3sv4sndlu403jcn2sz2gytqggzamrjghtt05kvkvpcp0a79gmy3nt6jsn98ad2xs8de6sl9qmgvcvlqsq2smesf'
           'hwpr27j0kpgk7prlvewkk639e2c080wyc43epy04hegwgv8k')
BOLT11 = (  # mainnet: the BOLT 11 spec's «1 cup coffee» vector of tests/test_bolt11.py
    'lnbc1m1ps9zprzpp5qqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqypqsp5zyg3zyg3zyg3zyg3zyg3zyg3zyg3'
    'zyg3zyg3zyg3zyg3zyg3zygsdq5xysxxatsyp3k7enxv4jsxqzpu9qy9qsqw8l2pulslacwjt86vle3sgfdmcct5v34gtcpfnujs'
    'f6ufqa7v7jzdpddnwgte82wkscdlwfwucrgn8z36rv9hzk5mukltteh0yqephqpk5vegu')
PLATURUM_KEY = {'v': 1, 'address': 'alice@example.com', 'domain': 'example.com', 'callback_host': 'example.com',
                'action': None}


def onchain(time_, exp):
    return {'amount_msat': 10_000_000, 'message': 'm', 'time': time_, 'exp': exp, 'height': 0, 'bip70': None,
            'outputs': [], 'lightning_invoice': None}


def request(time_, exp):
    """a request as Request stores it (no lightning_invoice field)"""
    d = onchain(time_, exp)
    del d['lightning_invoice']
    d['payment_hash'] = None
    return d


def lightning(invoice):
    return {'amount_msat': None, 'message': 'm', 'time': 1615922274, 'exp': 0, 'outputs': None, 'height': 0,
            'bip70': None, 'lightning_invoice': invoice}


class TestUpgrade75Boundaries(ElectrumTestCase):

    def upgrade(self, invoices: dict, requests: dict = None) -> WalletDB:
        data = {
            'seed_version': 74,
            'wallet_type': 'imported',
            'addresses': {'1EiEUk9pa2BDy1bZhjWXcU9RXpX8mmM7xi': {}},
            'invoices': invoices,
            'payment_requests': requests or {},
            'platurum_lnurl_pay_records': {'k': PLATURUM_KEY},
        }
        return WalletDB(json.dumps(data), storage=None, upgrade=True)

    def test_c2_the_bounds_of_time_and_exp(self):
        db = self.upgrade({'exp_max': onchain(1700000000, 34359738367), 'exp_over': onchain(1700000000, 34359738368),
                           'time_minus_1': onchain(-1, 0), 'time_zero': onchain(0, 0)},
                          {'req_over': request(1700000000, 34359738368), 'req_ok': request(1700000000, 3600)})
        self.assertEqual((75, ['exp_max', 'time_zero'], ['req_ok']),
                         (db.get('seed_version'), sorted(db.get_dict('invoices')), sorted(db.get_dict('payment_requests'))))

    def test_c2_bolt12_kept_when_it_decodes_deleted_when_not(self):
        # the precondition: the cut invoice breaks the decoder with something other than a ValueError (edit E8)
        try:
            BOLT12Invoice.decode(LNI_CUT)
        except Exception as e:
            self.assertNotIsInstance(e, ValueError)
        else:
            self.fail('the cut invoice decoded')
        db = self.upgrade({'lni_ok': lightning(LNI), 'lni_cut': lightning(LNI_CUT), 'bolt11_ok': lightning(BOLT11)})
        self.assertEqual(['bolt11_ok', 'lni_ok'], sorted(db.get_dict('invoices')))

    def test_c2_keys_outside_the_two_dicts_are_untouched(self):
        db = self.upgrade({'exp_over': onchain(1700000000, 34359738368)})
        self.assertEqual(({'k': PLATURUM_KEY}, 75, 75),
                         (dict(db.get_dict('platurum_lnurl_pay_records')), db.get('seed_version'), FINAL_SEED_VERSION))
