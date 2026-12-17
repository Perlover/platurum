import os
import asyncio
from unittest.mock import patch

from electrum import SimpleConfig
from electrum.invoices import Invoice
from electrum.payment_identifier import (
    maybe_extract_bech32_lightning_payment_identifier, PaymentIdentifier, PaymentIdentifierType,
    PaymentIdentifierState, invoice_from_payment_identifier, remove_uri_prefix, outputs_to_multiline_csv,
)
from electrum.lnurl import LNURL6Data, LNURL3Data, LNURLError
from electrum.transaction import PartialTxOutput

from . import ElectrumTestCase
from . import restore_wallet_from_text__for_unittest


class WalletMock:
    def __init__(self, electrum_path):
        self.config = SimpleConfig({
            'electrum_path': electrum_path,
            'decimal_point': 5
        })
        self.contacts = None


class TestPaymentIdentifier(ElectrumTestCase):
    def setUp(self):
        super().setUp()
        self.wallet = WalletMock(self.electrum_path)

        self.config = SimpleConfig({
            'electrum_path': self.electrum_path,
            'decimal_point': 5
        })
        self.wallet2_path = os.path.join(self.electrum_path, "somewallet2")

    def test_maybe_extract_bech32_lightning_payment_identifier(self):
        bolt11 = "lnbc1ps9zprzpp5qqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqypqsp5zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zygsdqq9qypqszpyrpe4tym8d3q87d43cgdhhlsrt78epu7u99mkzttmt2wtsx0304rrw50addkryfrd3vn3zy467vxwlmf4uz7yvntuwjr2hqjl9lw5cqwtp2dy"
        bolt12 = "lno1pqpzacq2qqgwuquxfmcztl0gldv8mxy3sm8x5jscdz27u39fy6luxu8zcdn9j73l3uprukkghkdufdz6adxl0ejhy0lmzfykj08u6df9v4v2c93qknz8eggzq2jyyszrrt35mmkyl7efrv5x8a3wspk07pghey4a5kcm4ef76p0ksqpnh7fqgmq9eaf7ntqspcksqkqk8ngvjtjp585mqw3qata3xe8aycgkpprk87yqcxhh705dxauxkghsc9xywqpez7lt5gw67kqwejl83unmuc7r44h32durffs4rmpcgrhxa8x8y9gqxgy9w2tqgpxqk0tl487a9ssuchyh5p9t3le3n5ylhevggk6ly8wzxvds0jawct4spe2tzqfp5d34kah9ss"
        lnurl = "lnurl1dp68gurn8ghj7um9wfmxjcm99e5k7telwy7nxenrxvmrgdtzxsenjcm98pjnwxq96s9"
        self.assertEqual(bolt11, maybe_extract_bech32_lightning_payment_identifier(f"{bolt11}".upper()))
        self.assertEqual(bolt11, maybe_extract_bech32_lightning_payment_identifier(f"lightning:{bolt11}"))
        self.assertEqual(bolt11, maybe_extract_bech32_lightning_payment_identifier(f"  lightning:{bolt11}   ".upper()))
        self.assertEqual(bolt12, maybe_extract_bech32_lightning_payment_identifier(f"{bolt12}".upper()))
        self.assertEqual(bolt12, maybe_extract_bech32_lightning_payment_identifier(f"lightning:{bolt12}"))
        self.assertEqual(bolt12, maybe_extract_bech32_lightning_payment_identifier(f"  lightning:{bolt12}   ".upper()))
        self.assertEqual(lnurl, maybe_extract_bech32_lightning_payment_identifier(lnurl))
        self.assertEqual(lnurl, maybe_extract_bech32_lightning_payment_identifier(f"  lightning:{lnurl}   ".upper()))

        self.assertEqual(None, maybe_extract_bech32_lightning_payment_identifier(f"bitcoin:{bolt11}"))
        self.assertEqual(None, maybe_extract_bech32_lightning_payment_identifier(f"bitcoin:{bolt12}"))
        self.assertEqual(None, maybe_extract_bech32_lightning_payment_identifier(f":{bolt11}"))
        self.assertEqual(None, maybe_extract_bech32_lightning_payment_identifier(f":{bolt12}"))
        self.assertEqual(None, maybe_extract_bech32_lightning_payment_identifier(f"garbage text"))

    def test_remove_uri_prefix(self):
        lightning, bitcoin = 'lightning', 'bitcoin'
        tests = (
            (lightning, '', ''),
            (lightning, 'lightning:test', 'test'),
            (lightning, 'bitcoin:test', 'bitcoin:test'),
            (lightning, 'lightningtest', 'lightningtest'),
            (lightning, 'lightning test', 'lightning test'),
            (bitcoin, 'lightning:test', 'lightning:test'),
            (bitcoin, 'bitcoin:test', 'test'),
            (bitcoin, 'bitcoin', 'bitcoin'),
            (bitcoin, 'bitcoin:', ''),
        )
        for prefix, input_str, expected_output_str in tests:
            output_str = remove_uri_prefix(input_str, prefix=prefix)
            self.assertEqual(expected_output_str, output_str, msg=output_str)
        with self.assertRaises(AssertionError):
            remove_uri_prefix(data=1234, prefix="test")

    def test_bolt11(self):
        # no amount, no fallback address
        bolt11 = 'lnbc1ps9zprzpp5qqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqypqsp5zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zygsr9yq20q82gphp2nflc7jtzrcazrra7wwgzxqc8u7754cdlpfrmccae92qgzqvzq2ps8pqqqqqqpqqqqq9qqqvpeuqafqxu92d8lr6fvg0r5gv0heeeqgcrqlnm6jhphu9y00rrhy4grqszsvpcgpy9qqqqqqgqqqqq7qqzqhp58yjmdan79s6qqdhdzgynm4zwqd5d7xmw5fk98klysy043l2ahrqs9qy9qsq9s2256hf3kmf539hhds9uh30expkc6ulzd29zatpz60g292lu85reau6e4zpdlchsg4eprgk96a82ejdlyhfqx684xdzzepklfx6r2cpga5nw2'
        for pi_str in [
            f'{bolt11}',
            f'  {bolt11}',
            f'{bolt11}  ',
            f'lightning:{bolt11}',
            f'  lightning:{bolt11}',
            f'lightning:{bolt11}  ',
            f'lightning:{bolt11.upper()}',
            f'lightning:{bolt11}'.upper(),
        ]:
            pi = PaymentIdentifier(None, pi_str)
            self.assertTrue(pi.is_valid())
            self.assertEqual(PaymentIdentifierType.BOLT11, pi.type)
            self.assertFalse(pi.is_amount_locked())
            self.assertFalse(pi.is_error())
            self.assertIsNotNone(pi.bolt11)

        for pi_str in [
            f'lightning:  {bolt11}',
            f'bitcoin:{bolt11}'
        ]:
            pi = PaymentIdentifier(None, pi_str)
            self.assertFalse(pi.is_valid())

        # amount, fallback address
        bolt_11_w_fallback = 'lnbc241ps9zprzpp5qqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqypqsp5zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zygsr9yq20q82gphp2nflc7jtzrcazrra7wwgzxqc8u7754cdlpfrmccae92qgzqvzq2ps8pqqqqqqpqqqqq9qqqvpeuqafqxu92d8lr6fvg0r5gv0heeeqgcrqlnm6jhphu9y00rrhy4grqszsvpcgpy9qqqqqqgqqqqq7qqzqfpp3qjmp7lwpagxun9pygexvgpjdc4jdj85fhp58yjmdan79s6qqdhdzgynm4zwqd5d7xmw5fk98klysy043l2ahrqs9qy9qsqfnk063vsrgjx7l6td6v42skuxql7epn5tmrl4qte2e78nqnsjlgjg3sgkxreqex5fw4c9chnvtc2hykqnyxr84zwfr8f3d9q3h0nfdgqenlzvj'

        pi = PaymentIdentifier(None, bolt_11_w_fallback)
        self.assertTrue(pi.is_valid())
        self.assertEqual(PaymentIdentifierType.BOLT11, pi.type)
        self.assertIsNotNone(pi.bolt11)
        self.assertTrue(pi.is_lightning())
        self.assertTrue(pi.is_onchain())
        self.assertTrue(pi.is_amount_locked())

        self.assertFalse(pi.is_error())
        self.assertFalse(pi.need_resolve())
        self.assertFalse(pi.need_finalize())
        self.assertFalse(pi.is_multiline())

    def test_bolt12(self):
        offers = [
            ('lno1pqpzacq2qqgwuquxfmcztl0gldv8mxy3sm8x5jscdz27u39fy6luxu8zcdn9j73l3up5nwlwchur9zukwx743mvm0rvftrhskna22pcvtkyhufn5rc97j3gzqffs859lkadpfasgwxj47xvml7jgekez0lpfuwzhegyxsn2lzdx86qpny7xrmgwj6lphxcfauu22kenqnty4tqdlgnh8tyg87lamqe84nmh2vn0a2n908l7z7cfjghjsuusv7k079upfw0x7dpzavqpwj8swx9ee9q9cumg07fk4gvlajyhy6lfjv0cfe9gqxg0gykehtgjkxwzz24rqdssj4fjcm8xhv2rwel04ed4up2h5sf8n6y7scr0q5rt65k06s6u3mvefzer7qq', True),
            ('lno1pgqppmsrse80qf0aara4slvcjxrvu6j2rp5ftmjy4yntlsmsutpkvkt6878s9h02lqjy3hxc0x67pvwmu3evl6nsnvyy6adl2vn0dym4m2hdtrlnqgprp7jxwvnz5zj7xhz0fwel78cj0u90zgzpwr6we8j0nwzuv5tx9egqxdn72n27tdyers8ffdc2n75cydcl4tkd5lee0trwaekj9luzz5ydqh6cz07448ldts3yzkdk09ekl9t53ryq9lvvpuq90cmylys5saumem93wtvfd77z4alynefyj7ua7kr69dnfqqet7nsydwqa9ghdfy8udkc7x86ydl5l4nrsctfl8d3w4ejcceh9zqh0acy4cc4rcv6wv7zr6gh7fwsjzu8q', False),
        ]
        for bolt12, amount_locked in offers:
            for valid_pi_str in [
                f'{bolt12}',
                f'  {bolt12}',
                f'{bolt12}  ',
                f'lightning:{bolt12}',
                f'  lightning:{bolt12}',
                f'lightning:{bolt12}  ',
                f'lightning:{bolt12.upper()}',
                f'lightning:{bolt12}'.upper(),
            ]:
                pi = PaymentIdentifier(None, valid_pi_str)
                self.assertTrue(pi.is_valid())
                self.assertEqual(PaymentIdentifierType.BOLT12_OFFER, pi.type)
                self.assertEqual(pi.is_amount_locked(), amount_locked)
                self.assertFalse(pi.is_error())
                self.assertIsNotNone(pi.bolt12_offer)
                self.assertTrue(pi.need_finalize())
                self.assertFalse(pi.is_multiline())

            for invalid_pi_str in [
                f'lightning:  {bolt12}',
                f'bitcoin:{bolt12}'
            ]:
                pi = PaymentIdentifier(None, invalid_pi_str)
                self.assertFalse(pi.is_valid())

    def test_bip21(self):
        bip21 = 'bitcoin:bc1qj3zx2zc4rpv3npzmznxhdxzn0wm7pzqp8p2293?message=unit_test'
        for pi_str in [
            f'{bip21}',
            f'  {bip21}',
            f'{bip21}  ',
            f'{bip21}'.upper(),
        ]:
            pi = PaymentIdentifier(None, pi_str)
            self.assertTrue(pi.is_available())
            self.assertFalse(pi.is_lightning())
            self.assertTrue(pi.is_onchain())
            self.assertIsNotNone(pi.bip21)

        # amount, expired, message
        bip21 = 'bitcoin:bc1qy7ps80x5csdqpfcekn97qfljxtg2lrya8826ds?amount=0.001&message=unit_test&time=1707382023&exp=3600'

        pi = PaymentIdentifier(None, bip21)
        self.assertTrue(pi.is_available())
        self.assertFalse(pi.is_lightning())
        self.assertTrue(pi.is_onchain())
        self.assertIsNotNone(pi.bip21)

        self.assertTrue(pi.has_expired())
        self.assertEqual('unit_test', pi.bip21.get('message'))

        # amount, expired, message, lightning w matching amount
        bip21 = 'bitcoin:1RustyRX2oai4EYYDpQGWvEL62BBGqN9T?amount=0.001&message=unit_test&time=1707382023&exp=3600&lightning=lnbc1m1ps9zprzpp5qqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqypqsp5zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zygsdq5xysxxatsyp3k7enxv4jsxqzpu9qy9qsqw8l2pulslacwjt86vle3sgfdmcct5v34gtcpfnujsf6ufqa7v7jzdpddnwgte82wkscdlwfwucrgn8z36rv9hzk5mukltteh0yqephqpk5vegu'

        pi = PaymentIdentifier(None, bip21)
        self.assertTrue(pi.is_available())
        self.assertTrue(pi.is_lightning())
        self.assertTrue(pi.is_onchain())
        self.assertIsNotNone(pi.bip21)
        self.assertIsNotNone(pi.bolt11)

        self.assertTrue(pi.has_expired())
        self.assertEqual('unit_test', pi.bip21.get('message'))

        # amount, expired, message, lightning w non-matching amount
        bip21 = 'bitcoin:1RustyRX2oai4EYYDpQGWvEL62BBGqN9T?amount=0.01&message=unit_test&time=1707382023&exp=3600&lightning=lnbc20m1pvjluezpp5qqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqypqhp58yjmdan79s6qqdhdzgynm4zwqd5d7xmw5fk98klysy043l2ahrqsfpp3qjmp7lwpagxun9pygexvgpjdc4jdj85fr9yq20q82gphp2nflc7jtzrcazrra7wwgzxqc8u7754cdlpfrmccae92qgzqvzq2ps8pqqqqqqpqqqqq9qqqvpeuqafqxu92d8lr6fvg0r5gv0heeeqgcrqlnm6jhphu9y00rrhy4grqszsvpcgpy9qqqqqqgqqqqq7qqzqj9n4evl6mr5aj9f58zp6fyjzup6ywn3x6sk8akg5v4tgn2q8g4fhx05wf6juaxu9760yp46454gpg5mtzgerlzezqcqvjnhjh8z3g2qqdhhwkj'

        pi = PaymentIdentifier(None, bip21)
        self.assertFalse(pi.is_valid())

        # amount bounds
        bip21 = 'bitcoin:1RustyRX2oai4EYYDpQGWvEL62BBGqN9T?amount=-1'
        pi = PaymentIdentifier(None, bip21)
        self.assertFalse(pi.is_valid())

        bip21 = 'bitcoin:1RustyRX2oai4EYYDpQGWvEL62BBGqN9T?amount=21000001'
        pi = PaymentIdentifier(None, bip21)
        self.assertFalse(pi.is_valid())

        bip21 = 'bitcoin:1RustyRX2oai4EYYDpQGWvEL62BBGqN9T?amount=0'
        pi = PaymentIdentifier(None, bip21)
        self.assertFalse(pi.is_valid())

    def test_lnurl_basic(self):
        """Test basic LNURL parsing without resolve"""
        valid_lnurl = 'lnurl1dp68gurn8ghj7um9wfmxjcm99e5k7telwy7nxenrxvmrgdtzxsenjcm98pjnwxq96s9'
        pi = PaymentIdentifier(None, valid_lnurl)
        self.assertTrue(pi.is_valid())
        self.assertEqual(PaymentIdentifierType.LNURL, pi.type)
        self.assertFalse(pi.is_available())
        self.assertTrue(pi.need_resolve())
        self.assertEqual(PaymentIdentifierState.NEED_RESOLVE, pi.state)

        # Test with lightning: prefix
        lightning_lnurl = f'lightning:{valid_lnurl}'
        pi = PaymentIdentifier(None, lightning_lnurl)
        self.assertTrue(pi.is_valid())
        self.assertEqual(PaymentIdentifierType.LNURL, pi.type)
        self.assertTrue(pi.need_resolve())

        # test with lud17 prefix
        unsupported_lud_17_lnurl_c = f"lnurlc://service.io/?q=3fc3645b439ce8e7"
        pi = PaymentIdentifier(None, unsupported_lud_17_lnurl_c)
        self.assertFalse(pi.is_valid())

        valid_lud_17_lnurl_w = f"lnurlw://service.io/?q=3fc3645b439ce8e7"
        pi = PaymentIdentifier(None, valid_lud_17_lnurl_w)
        self.assertTrue(pi.is_valid())
        self.assertEqual(PaymentIdentifierType.LNURL, pi.type)
        self.assertTrue(pi.need_resolve())

    @patch('electrum.payment_identifier.request_lnurl')
    def test_lnurl_pay_resolve(self, mock_request_lnurl):
        """Test LNURL-pay (LNURL6) with mocked resolve"""
        valid_lnurl = 'LNURL1DP68GURN8GHJ7MRWVF5HGUEWD3HXZERYWFJHXUEWVDHK6TMVDE6HYMRS9ANRV46DXETQPJQCS4'

        # Mock lnurl-p response
        mock_lnurl6_data = LNURL6Data(
            callback_url='https://example.com/lnurl-pay',
            max_sendable_sat=1_000_000,
            min_sendable_sat=1_000,
            metadata_plaintext='Test payment',
            comment_allowed=100,
        )
        mock_request_lnurl.return_value = mock_lnurl6_data

        pi = PaymentIdentifier(None, valid_lnurl)
        self.assertTrue(pi.need_resolve())
        self.assertEqual(PaymentIdentifierType.LNURL, pi.type)

        async def run_resolve():
            await pi._do_resolve()

        asyncio.run(run_resolve())

        self.assertEqual(PaymentIdentifierType.LNURLP, pi.type)
        self.assertEqual(PaymentIdentifierState.LNURLP_FINALIZE, pi.state)
        self.assertTrue(pi.need_finalize())
        self.assertIsNotNone(pi.lnurl_data)
        self.assertTrue(isinstance(pi.lnurl_data, LNURL6Data))
        self.assertEqual(1_000, pi.lnurl_data.min_sendable_sat)
        self.assertEqual(1_000_000, pi.lnurl_data.max_sendable_sat)
        self.assertEqual('Test payment', pi.lnurl_data.metadata_plaintext)
        self.assertEqual(100, pi.lnurl_data.comment_allowed)

    @patch('electrum.payment_identifier.request_lnurl')
    def test_lnurl_withdraw_resolve(self, mock_request_lnurl):
        """Test LNURL-withdraw (LNURL3) with mocked resolve"""
        valid_lnurl = 'LNURL1DP68GURN8GHJ7MRWVF5HGUEWD3HXZERYWFJHXUEWVDHK6TM4WPNHYCTYV4EJ7DFCVGENSDPH8QCRZETXVGCXGCMPVFJR' \
                        'WENP8P3NJEP3XE3NQWRPXFJR2VRRVSCX2V33V5UNVC3SXP3RXCFSVFSKVWPCV3SKZWTP8YUZ7AMFW35XGUNPWUHKZURF9AMRZT' \
                        'MVDE6HYMP0FETHVUNZDAMHQ7JSF4RX73TZ2VU9Z3J3GVMSLCJ57F'

        # Mock lnurl-w response
        mock_lnurl3_data = LNURL3Data(
            callback_url='https://example.com/lnurl-withdraw',
            k1='test-k1-value',
            default_description='Test withdrawal',
            min_withdrawable_sat=1_000,
            max_withdrawable_sat=500_000,
        )
        mock_request_lnurl.return_value = mock_lnurl3_data

        pi = PaymentIdentifier(None, valid_lnurl)
        self.assertTrue(pi.need_resolve())
        self.assertEqual(PaymentIdentifierType.LNURL, pi.type)

        async def run_resolve():
            await pi._do_resolve()

        asyncio.run(run_resolve())

        self.assertEqual(PaymentIdentifierType.LNURLW, pi.type)
        self.assertEqual(PaymentIdentifierState.LNURLW_FINALIZE, pi.state)
        self.assertIsNotNone(pi.lnurl_data)
        self.assertEqual('test-k1-value', pi.lnurl_data.k1)
        self.assertEqual('Test withdrawal', pi.lnurl_data.default_description)
        self.assertEqual(1000, pi.lnurl_data.min_withdrawable_sat)
        self.assertEqual(500000, pi.lnurl_data.max_withdrawable_sat)

    @patch('electrum.payment_identifier.request_lnurl')
    def test_lnurl_resolve_error(self, mock_request_lnurl):
        """Test LNURL resolve error handling"""
        lnurl = 'LNURL1DP68GURN8GHJ7MRWVF5HGUEWD3HXZERYWFJHXUEWVDHK6TM4WPNHYCTYV4EJ7DFCVGENSDPH8QCRZETXVGCXGCMPVFJR' \
                  'WENP8P3NJEP3XE3NQWRPXFJR2VRRVSCX2V33V5UNVC3SXP3RXCFSVFSKVWPCV3SKZWTP8YUZ7AMFW35XGUNPWUHKZURF9AMRZT' \
                  'MVDE6HYMP0FETHVUNZDAMHQ7JSF4RX73TZ2VU9Z3J3GVMSLCJ57F'

        # Mock LNURL error
        mock_request_lnurl.side_effect = LNURLError("Server error")

        pi = PaymentIdentifier(None, lnurl)
        self.assertTrue(pi.need_resolve())

        async def run_resolve():
            await pi._do_resolve()

        asyncio.run(run_resolve())

        self.assertEqual(PaymentIdentifierState.ERROR, pi.state)
        self.assertTrue(pi.is_error())
        self.assertIn("Server error", pi.get_error())

    def test_multiline(self):
        pi_str = '\n'.join([
            'bc1qj3zx2zc4rpv3npzmznxhdxzn0wm7pzqp8p2293,0.01',
            'bc1q66ex4c3vek4cdmrfjxtssmtguvs3r30pf42jpj,0.01',
        ])
        pi = PaymentIdentifier(self.wallet, pi_str)
        self.assertTrue(pi.is_valid())
        self.assertTrue(pi.is_multiline())
        self.assertFalse(pi.is_multiline_max())
        self.assertIsNotNone(pi.multiline_outputs)
        self.assertEqual(2, len(pi.multiline_outputs))
        self.assertTrue(all(lambda x: isinstance(x, PartialTxOutput) for x in pi.multiline_outputs))
        self.assertEqual(1000, pi.multiline_outputs[0].value)
        self.assertEqual(1000, pi.multiline_outputs[1].value)
        self.assertEqual(pi_str, outputs_to_multiline_csv(pi.multiline_outputs, self.config))

        pi_str = '\n'.join([
            'bc1qj3zx2zc4rpv3npzmznxhdxzn0wm7pzqp8p2293,0.01',
            'bc1q66ex4c3vek4cdmrfjxtssmtguvs3r30pf42jpj,0.01',
            'bc1qy7ps80x5csdqpfcekn97qfljxtg2lrya8826ds,!',
        ])
        pi = PaymentIdentifier(self.wallet, pi_str)
        self.assertTrue(pi.is_valid())
        self.assertTrue(pi.is_multiline())
        self.assertTrue(pi.is_multiline_max())
        self.assertIsNotNone(pi.multiline_outputs)
        self.assertEqual(3, len(pi.multiline_outputs))
        self.assertTrue(all(lambda x: isinstance(x, PartialTxOutput) for x in pi.multiline_outputs))
        self.assertEqual(1000, pi.multiline_outputs[0].value)
        self.assertEqual(1000, pi.multiline_outputs[1].value)
        self.assertEqual('!', pi.multiline_outputs[2].value)
        self.assertEqual(pi_str, outputs_to_multiline_csv(pi.multiline_outputs, self.config))

        pi_str = '\n'.join([
            'bc1qj3zx2zc4rpv3npzmznxhdxzn0wm7pzqp8p2293,0.01',
            'bc1q66ex4c3vek4cdmrfjxtssmtguvs3r30pf42jpj,2!',
            'bc1qy7ps80x5csdqpfcekn97qfljxtg2lrya8826ds,3!',
        ])
        pi = PaymentIdentifier(self.wallet, pi_str)
        self.assertTrue(pi.is_valid())
        self.assertTrue(pi.is_multiline())
        self.assertTrue(pi.is_multiline_max())
        self.assertIsNotNone(pi.multiline_outputs)
        self.assertEqual(3, len(pi.multiline_outputs))
        self.assertTrue(all(lambda x: isinstance(x, PartialTxOutput) for x in pi.multiline_outputs))
        self.assertEqual(1000, pi.multiline_outputs[0].value)
        self.assertEqual('2!', pi.multiline_outputs[1].value)
        self.assertEqual('3!', pi.multiline_outputs[2].value)

        pi_str = '\n'.join([
            'bc1qj3zx2zc4rpv3npzmznxhdxzn0wm7pzqp8p2293,0.01',
            'script(OP_RETURN baddc0ffee),0',
            'script(OP_0 OP_1NEGATE OP_16 ' + 'aa' * 80 + ' ' + 'bb' * 300 + '),0',  # every push encoding
        ])
        pi = PaymentIdentifier(self.wallet, pi_str)
        self.assertTrue(pi.is_valid())
        self.assertTrue(pi.is_multiline())
        self.assertIsNotNone(pi.multiline_outputs)
        self.assertEqual(3, len(pi.multiline_outputs))
        self.assertTrue(all(lambda x: isinstance(x, PartialTxOutput) for x in pi.multiline_outputs))
        self.assertEqual(1000, pi.multiline_outputs[0].value)
        self.assertEqual(0, pi.multiline_outputs[1].value)
        self.assertEqual(0, pi.multiline_outputs[2].value)
        self.assertEqual(pi_str, outputs_to_multiline_csv(pi.multiline_outputs, self.config))

        # disallow negative output values
        pi_str = '\n'.join([
            'bc1qj3zx2zc4rpv3npzmznxhdxzn0wm7pzqp8p2293,-0.01',
        ])
        pi = PaymentIdentifier(self.wallet, pi_str)
        self.assertFalse(pi.is_valid())
        self.assertTrue(pi.is_multiline())
        self.assertIsNotNone(pi.error)

    def test_spk(self):
        address = 'bc1qj3zx2zc4rpv3npzmznxhdxzn0wm7pzqp8p2293'
        for pi_str in [
            f'{address}',
            f'  {address}',
            f'{address}  ',
            f'{address}'.upper(),
        ]:
            pi = PaymentIdentifier(None, pi_str)
            self.assertTrue(pi.is_valid())
            self.assertTrue(pi.is_available())

        spk = 'script(OP_RETURN baddc0ffee)'
        for pi_str in [
            f'{spk}',
            f'  {spk}',
            f'{spk}  ',
        ]:
            pi = PaymentIdentifier(None, pi_str)
            self.assertTrue(pi.is_valid())
            self.assertTrue(pi.is_available())

    def test_email_and_domain(self):
        # TODO resolve mock
        domain_pi_strings = (
            'some.domain',
            'some.weird.but.valid.domain',
            'lnbcsome.weird.but.valid.domain',
            'bc1qsome.weird.but.valid.domain',
            'lnurlsome.weird.but.valid.domain',
        )
        for pi_str in domain_pi_strings:
            pi = PaymentIdentifier(None, pi_str)
            self.assertTrue(pi.is_valid())
            self.assertEqual(PaymentIdentifierType.DOMAINLIKE, pi.type)
            self.assertFalse(pi.is_available())
            self.assertTrue(pi.need_resolve())

        email_pi_strings = (
            'user@some.domain',
            'user@some.weird.but.valid.domain',
            'lnbcuser@some.domain',
            'lnurluser@some.domain',
            'bc1quser@some.domain',
            'lightning:user@some.domain',
            'lightning:user@some.weird.but.valid.domain',
            'lightning:lnbcuser@some.domain',
            'lightning:lnurluser@some.domain',
            'lightning:bc1quser@some.domain',
        )
        for pi_str in email_pi_strings:
            pi = PaymentIdentifier(None, pi_str)
            self.assertTrue(pi.is_valid())
            self.assertEqual(PaymentIdentifierType.EMAILLIKE, pi.type)
            self.assertFalse(pi.is_available())
            self.assertTrue(pi.need_resolve())

    async def test_invoice_from_payment_identifier(self):
        # amount, expired, message, lightning w matching amount
        bip21 = 'bitcoin:1RustyRX2oai4EYYDpQGWvEL62BBGqN9T?amount=0.001&message=unit_test&time=1707382023&exp=3600&lightning=lnbc1m1ps9zprzpp5qqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqypqsp5zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zygsdq5xysxxatsyp3k7enxv4jsxqzpu9qy9qsqw8l2pulslacwjt86vle3sgfdmcct5v34gtcpfnujsf6ufqa7v7jzdpddnwgte82wkscdlwfwucrgn8z36rv9hzk5mukltteh0yqephqpk5vegu'

        pi = PaymentIdentifier(None, bip21)
        invoice = invoice_from_payment_identifier(pi, None, None)
        self.assertTrue(isinstance(invoice, Invoice))
        self.assertTrue(invoice.is_lightning())
        self.assertEqual(100_000_000, invoice.amount_msat)

        text = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'
        d = restore_wallet_from_text__for_unittest(text, path=self.wallet2_path, config=self.config)
        wallet2 = d['wallet']  # type: Standard_Wallet

        # no amount bip21+lightning, MAX amount passed
        bip21 = 'bitcoin:1RustyRX2oai4EYYDpQGWvEL62BBGqN9T?message=unit_test&time=1707382023&exp=3600&lightning=lnbc1ps9zprzpp5qqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqypqsp5zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zygsdqq9qypqszpyrpe4tym8d3q87d43cgdhhlsrt78epu7u99mkzttmt2wtsx0304rrw50addkryfrd3vn3zy467vxwlmf4uz7yvntuwjr2hqjl9lw5cqwtp2dy'
        pi = PaymentIdentifier(None, bip21)
        invoice = invoice_from_payment_identifier(pi, wallet2, '!')
        self.assertTrue(isinstance(invoice, Invoice))
        self.assertFalse(invoice.is_lightning())

        # no amount lightning, MAX amount passed -> expect raise
        bolt11 = 'lightning:lnbc1ps9zprzpp5qqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqypqsp5zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zygsdqq9qypqszpyrpe4tym8d3q87d43cgdhhlsrt78epu7u99mkzttmt2wtsx0304rrw50addkryfrd3vn3zy467vxwlmf4uz7yvntuwjr2hqjl9lw5cqwtp2dy'
        pi = PaymentIdentifier(None, bolt11)
        with self.assertRaises(AssertionError):
            invoice_from_payment_identifier(pi, wallet2, '!')
        invoice = invoice_from_payment_identifier(pi, wallet2, 1)
        self.assertEqual(1000, invoice.amount_msat)


# ---------------------------------------------------------------------------------------------------------------------
# Platurum, track privacy-send (board item BR-249): the Android app does not look up OpenAlias, whose DNS query goes to
# Google's server past the proxy (dnssec.query). PaymentIdentifier(..., openalias=False) — what the app passes
# (tests/qml/test_qml_privacy_send.py drives the app's resolver) — sends `name@domain` to its LNURL-pay server only,
# and finds nothing for a bare domain; the default (the desktop) still asks DNS. Stand-ins: the network of LNURL
# (privacy_send_helpers.NetHttp) and every way to DNS (privacy_send_helpers.Dns, counted, also while the loop runs
# on after the resolution: privacy_send_helpers.run_what_was_started). The cell's wallet holds
# real Contacts, so that Electrum's OpenAlias lookup reaches DNS (without contacts it stops before). Expected values by
# hand: the LNURL-pay address of LUD-16, the OpenAlias name of the OA standard ('@' becomes '.'), the data of the
# payRequest of tests/test_lnurl_error.py.

from dns.rdatatype import TXT

from .privacy_send_helpers import Dns, NetHttp, run_what_was_started
from .test_lnurl_error import PAY_REQUEST, FIRST_STEP_URL, CALLBACK_URL


class _ContactsDb(dict):
    """what Contacts reads and writes of a wallet's db"""
    def put(self, key, value):
        self[key] = value


class _WalletWithContacts:
    def __init__(self, electrum_path, contacts):
        from electrum.contacts import Contacts
        self.config = SimpleConfig({'electrum_path': electrum_path})
        self.contacts = Contacts(_ContactsDb(contacts=contacts))


class TestNoOpenAlias(ElectrumTestCase):
    # saved contacts of type openalias: a Lightning-address-like alias and a bare domain
    CONTACTS = {'pay@coffee.example': ('openalias', 'Coffee shop'), 'coffee.example': ('openalias', 'Bakery')}

    def setUp(self):
        super().setUp()
        self.wallet = _WalletWithContacts(self.electrum_path, self.CONTACTS)

    async def resolve(self, text, *, openalias, reply=PAY_REQUEST):
        pi = PaymentIdentifier(self.wallet, text, openalias=openalias)
        self.assertEqual(PaymentIdentifierState.NEED_RESOLVE, pi.state)
        with Dns() as dns_, NetHttp(reply) as http:
            await pi._do_resolve()
            await run_what_was_started()  # a lookup started and not awaited is counted too
        return pi, dns_.calls, http.calls

    def assertLightningAddress(self, pi):
        self.assertEqual((PaymentIdentifierType.LNADDR, PaymentIdentifierState.LNURLP_FINALIZE, FIRST_STEP_URL,
                          LNURL6Data(callback_url=CALLBACK_URL, max_sendable_sat=1000000, min_sendable_sat=1,
                                     metadata_plaintext='coffee', comment_allowed=2000), None),
                         (pi.type, pi.state, pi.lnurl, pi.lnurl_data, pi.error))

    async def test_a_lightning_address_goes_to_its_lnurl_server_only(self):
        for text in ('pay@coffee.example', 'lightning:pay@coffee.example', 'Pay@Coffee.Example'):
            with self.subTest(text=text):
                pi, dns_calls, http_calls = await self.resolve(text, openalias=False)
                self.assertEqual(([], [('get', FIRST_STEP_URL, None)]), (dns_calls, http_calls))
                self.assertLightningAddress(pi)

    async def test_a_bare_domain_is_not_found_without_asking_anyone(self):
        pi, dns_calls, http_calls = await self.resolve('coffee.example', openalias=False)
        self.assertEqual(([], [], PaymentIdentifierType.DOMAINLIKE, PaymentIdentifierState.NOT_FOUND, None, None),
                         (dns_calls, http_calls, pi.type, pi.state, pi.error, pi.openalias_data))

    async def test_a_server_that_is_not_lnurl_pay_is_not_found(self):
        for reply in ({'tag': 'withdrawRequest'}, {'tag': 'payRequest'}, ['x'], {}):
            with self.subTest(reply=reply):
                pi, dns_calls, http_calls = await self.resolve('pay@coffee.example', openalias=False, reply=reply)
                self.assertEqual(([], [('get', FIRST_STEP_URL, None)], PaymentIdentifierType.EMAILLIKE,
                                  PaymentIdentifierState.NOT_FOUND, None, None),
                                 (dns_calls, http_calls, pi.type, pi.state, pi.error, pi.server_error))

    async def test_saved_openalias_contacts(self):
        # the contact's alias is a Lightning address: asked of its LNURL-pay server, never of DNS
        pi, dns_calls, http_calls = await self.resolve('Coffee shop', openalias=False)
        self.assertEqual(([], [('get', FIRST_STEP_URL, None)]), (dns_calls, http_calls))
        self.assertLightningAddress(pi)
        # the contact's alias is a bare domain: not found, nobody asked
        pi, dns_calls, http_calls = await self.resolve('Bakery', openalias=False)
        self.assertEqual(([], [], PaymentIdentifierType.EMAILLIKE, PaymentIdentifierState.NOT_FOUND, None),
                         (dns_calls, http_calls, pi.type, pi.state, pi.error))

    async def test_the_default_still_asks_dns(self):
        """the desktop's behaviour, as in Electrum: the OpenAlias query goes out next to the LNURL request"""
        pi, dns_calls, http_calls = await self.resolve('pay@coffee.example', openalias=True)
        self.assertEqual(([('dnssec.query', 'pay.coffee.example', TXT)], [('get', FIRST_STEP_URL, None)]),
                         (dns_calls, http_calls))
        self.assertLightningAddress(pi)
        pi = PaymentIdentifier(self.wallet, 'coffee.example')  # the keyword left out
        with Dns() as dns_, NetHttp({}) as http:
            await pi._do_resolve()
            await run_what_was_started()
        self.assertEqual(([('dnssec.query', 'coffee.example', TXT)], [], PaymentIdentifierState.NOT_FOUND),
                         (dns_.calls, http.calls, pi.state))


# --- Platurum, track pay-parse (BR-566): the input table of the brief over the REAL parse (cell C1 of plan v1) ---
# Each row: what the person scans, pastes or opens -> (kind, state, the LNURL's URL, a BOLT11 invoice held, the
# sentence). Expected values: literals by hand — the URLs the LNURLs encode (tests/pay_parse_inputs.py: built by a
# second bech32 implementation, proven on LUD-01's example below), the sentences of the plan (check E1, E6, E9, E12).
from .pay_parse_inputs import (lnurl_of, LUD01, LUD01_URL, K1, PAY_URL, FAST_WITHDRAW_URL, LOGIN_URL, LOGIN_NO_PATH,
                               LOGIN_IDN_URL, IDN_ASCII, WEB_LINK, login, DUPLICATE)

_T = PaymentIdentifierType
_S = PaymentIdentifierState
_ADDR = 'bc1qj3zx2zc4rpv3npzmznxhdxzn0wm7pzqp8p2293'
# no amount, no fallback address (the literal of test_bolt11)
_B11 = ('lnbc1ps9zprzpp5qqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqypqsp5zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3'
        'zyg3zygsr9yq20q82gphp2nflc7jtzrcazrra7wwgzxqc8u7754cdlpfrmccae92qgzqvzq2ps8pqqqqqqpqqqqq9qqqvpeuqafqxu92d8lr6fvg0r'
        '5gv0heeeqgcrqlnm6jhphu9y00rrhy4grqszsvpcgpy9qqqqqqgqqqqq7qqzqhp58yjmdan79s6qqdhdzgynm4zwqd5d7xmw5fk98klysy043l2ah'
        'rqs9qy9qsq9s2256hf3kmf539hhds9uh30expkc6ulzd29zatpz60g292lu85reau6e4zpdlchsg4eprgk96a82ejdlyhfqx684xdzzepklfx6r2c'
        'pga5nw2')
# 0.001 BTC, the BIP21 of test_bip21 with the matching invoice
_B11_1M = ('lnbc1m1ps9zprzpp5qqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqypqsp5zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg'
           '3zyg3zyg3zygsdq5xysxxatsyp3k7enxv4jsxqzpu9qy9qsqw8l2pulslacwjt86vle3sgfdmcct5v34gtcpfnujsf6ufqa7v7jzdpddnwgte82'
           'wkscdlwfwucrgn8z36rv9hzk5mukltteh0yqephqpk5vegu')
_RUSTY = 'bitcoin:1RustyRX2oai4EYYDpQGWvEL62BBGqN9T?amount=0.001&message=unit_test&time=1707382023&exp=3600'
_LOGIN = lnurl_of(LOGIN_URL)
_TAG_IN_CAPITALS_URL = 'https://auth.other.example/l?TAG=login&k1=' + K1

PAY_PARSE_TABLE = (
    # on-chain address, BIP21 with and without amount: the send page as today
    (_ADDR, (_T.SPK, _S.AVAILABLE, None, False, None)),
    (f'bitcoin:{_ADDR}', (_T.BIP21, _S.AVAILABLE, None, False, None)),
    (f'bitcoin:{_ADDR}?amount=0.001', (_T.BIP21, _S.AVAILABLE, None, False, None)),
    # BIP21 with a BOLT11 invoice: as today
    (f'{_RUSTY}&lightning={_B11_1M}', (_T.BIP21, _S.AVAILABLE, None, True, None)),
    # BIP21 with an LNURL: that LNURL (address and amount ignored), the parameter's name in any case
    (f'bitcoin:{_ADDR}?amount=0.001&lightning={LUD01}', (_T.LNURL, _S.NEED_RESOLVE, LUD01_URL, False, None)),
    (f'bitcoin:{_ADDR}?LIGHTNING={LUD01.lower()}', (_T.LNURL, _S.NEED_RESOLVE, LUD01_URL, False, None)),
    (f'BITCOIN:{_ADDR.upper()}?lightning={LUD01}', (_T.LNURL, _S.NEED_RESOLVE, LUD01_URL, False, None)),
    # E9: two `lightning` parameters — same name: BIP21's Duplicate Key; different case: today's (the lower-case one)
    (f'{_RUSTY}&lightning={_B11_1M}&LIGHTNING={LUD01}', (_T.BIP21, _S.AVAILABLE, None, True, None)),
    (f'bitcoin:{_ADDR}?lightning={LUD01}&lightning={LUD01}',
     (_T.UNKNOWN, _S.INVALID, None, False, "Error parsing URI:\nDuplicate Key: 'lightning'")),
    # BOLT11, with and without `lightning:`, any case, spaces
    (_B11, (_T.BOLT11, _S.AVAILABLE, None, True, None)),
    (f'  lightning:{_B11.upper()}  ', (_T.BOLT11, _S.AVAILABLE, None, True, None)),
    # a Lightning address: LNURL-pay as today
    ('pay@coffee.example', (_T.EMAILLIKE, _S.NEED_RESOLVE, None, False, None)),
    # bech32 LNURL in both cases, with `lightning:`, with spaces
    (LUD01, (_T.LNURL, _S.NEED_RESOLVE, LUD01_URL, False, None)),
    (LUD01.lower(), (_T.LNURL, _S.NEED_RESOLVE, LUD01_URL, False, None)),
    (f' lightning:{LUD01} ', (_T.LNURL, _S.NEED_RESOLVE, LUD01_URL, False, None)),
    (f'LIGHTNING:{LUD01}', (_T.LNURL, _S.NEED_RESOLVE, LUD01_URL, False, None)),
    # LUD-17
    ('lnurlp://pay.coffee.example/lnurlp/7', (_T.LNURL, _S.NEED_RESOLVE, PAY_URL, False, None)),
    ('lnurlw://svc.example/lnurlw/9', (_T.LNURL, _S.NEED_RESOLVE, 'https://svc.example/lnurlw/9', False, None)),
    ('lnurlw://abcdefghijklmnop.onion/w', (_T.LNURL, _S.NEED_RESOLVE, 'http://abcdefghijklmnop.onion/w', False, None)),
    # LUD-01's fallback inside a web link: any other parameters, any position, any case of the name; any host (E5)
    (f'https://shop.example/landing?id=123&lightning={LUD01}&utm=x', (_T.LNURL, _S.NEED_RESOLVE, LUD01_URL, False, None)),
    (f'https://shop.example/?lightning={LUD01.lower()}', (_T.LNURL, _S.NEED_RESOLVE, LUD01_URL, False, None)),
    (f'HTTPS://SHOP.EXAMPLE/R?LIGHTNING={LUD01}', (_T.LNURL, _S.NEED_RESOLVE, LUD01_URL, False, None)),
    (f'https://bitcoin.exchange/w?lightning={LUD01}', (_T.LNURL, _S.NEED_RESOLVE, LUD01_URL, False, None)),
    (f'https://10.0.2.2:5001/w?lightning={LUD01}', (_T.LNURL, _S.NEED_RESOLVE, LUD01_URL, False, None)),
    (f'http://shop.example/r?lightning=lightning:{LUD01}', (_T.LNURL, _S.NEED_RESOLVE, LUD01_URL, False, None)),
    # scheme-less, with and without a path (E5); a host starting with `ln` is not taken for bech32
    (f'domain.example?lightning={LUD01}', (_T.LNURL, _S.NEED_RESOLVE, LUD01_URL, False, None)),
    (f'lnbits.example/w?lightning={LUD01}', (_T.LNURL, _S.NEED_RESOLVE, LUD01_URL, False, None)),
    # D3.5: a scheme-less link without `lightning=` is not taken as a web link; it goes on as before (domain-like)
    ('shop.example/landing?id=1', (_T.DOMAINLIKE, _S.NEED_RESOLVE, None, False, None)),
    # a fragment in a scheme-less link, as the parse treats it now: the fragment after the query is cut off; a `?`
    # inside the fragment starts the query that is read (an http(s) link never reads its fragment: the WEBLINK row
    # `https://x.example/#/w?...` below — the difference is accepted for now, review A4)
    (f'domain.example?lightning={LUD01}#x', (_T.LNURL, _S.NEED_RESOLVE, LUD01_URL, False, None)),
    (f'x.example/#/w?lightning={LUD01}', (_T.LNURL, _S.NEED_RESOLVE, LUD01_URL, False, None)),
    # two `lightning` parameters in a web link: invalid, none picked; a value that is not Lightning: invalid as today
    (f'https://shop.example/r?lightning={LUD01}&LIGHTNING={lnurl_of(PAY_URL)}', (_T.UNKNOWN, _S.INVALID, None, False,
                                                                               DUPLICATE)),
    ('https://shop.example/r?lightning=pay@coffee.example', (_T.UNKNOWN, _S.INVALID, None, False,
                                                            'Unknown payment identifier:\n'
                                                            'https://shop.example/r?lightning=pay@coffee.example')),
    # E12 (beyond the brief's table, taken by the coordinator): a BOLT11 invoice inside a web link
    (f'https://shop.example/r?lightning={_B11}', (_T.BOLT11, _S.AVAILABLE, None, True, None)),
    # login: keyauth:// with and without a path (E4), tag=login in a bech32 LNURL, in a web link, on lnurlw://
    (f'keyauth://site.example?tag=login&k1={K1}', (_T.LNURLAUTH, _S.INVALID, LOGIN_NO_PATH, False,
                                                  login('site.example'))),
    (f'keyauth://auth.other.example/l?tag=login&k1={K1}', (_T.LNURLAUTH, _S.INVALID, LOGIN_URL, False,
                                                          login('auth.other.example'))),
    # keyauth:// is a login by its scheme alone, without `tag=login` (LUD-17)
    (f'keyauth://site.example/l?k1={K1}', (_T.LNURLAUTH, _S.INVALID, f'https://site.example/l?k1={K1}', False,
                                           login('site.example'))),
    # E1, N1: an IDN host is named in its ASCII form
    (lnurl_of(LOGIN_IDN_URL), (_T.LNURLAUTH, _S.INVALID, LOGIN_IDN_URL, False, login(IDN_ASCII))),
    (_LOGIN, (_T.LNURLAUTH, _S.INVALID, LOGIN_URL, False, login('auth.other.example'))),
    (f'lightning:{_LOGIN.lower()}', (_T.LNURLAUTH, _S.INVALID, LOGIN_URL, False, login('auth.other.example'))),
    # E1: the login sentence names the LNURL's own host, never the web link's
    (f'https://shop.example/r?lightning={_LOGIN}', (_T.LNURLAUTH, _S.INVALID, LOGIN_URL, False,
                                                   login('auth.other.example'))),
    (f'bitcoin:{_ADDR}?lightning={_LOGIN}', (_T.LNURLAUTH, _S.INVALID, LOGIN_URL, False, login('auth.other.example'))),
    (f'lnurlw://auth.other.example/l?tag=login&k1={K1}', (_T.LNURLAUTH, _S.INVALID, LOGIN_URL, False,
                                                         login('auth.other.example'))),
    # E10: a `tag` that is not `login` (LUD-08 fast withdraw) is an LNURL to resolve, as today
    (lnurl_of(FAST_WITHDRAW_URL), (_T.LNURL, _S.NEED_RESOLVE, FAST_WITHDRAW_URL, False, None)),
    # review A-F2 (lnurl-safety plan v2 D3: the parameter named exactly `tag`): `TAG=login` is not a login
    (lnurl_of(_TAG_IN_CAPITALS_URL), (_T.LNURL, _S.NEED_RESOLVE, _TAG_IN_CAPITALS_URL, False, None)),
    # a web link without `lightning=`: the honest sentence (E6: also a block explorer's link, a fragment's parameter)
    ('https://shop.example/landing', (_T.WEBLINK, _S.INVALID, None, False, WEB_LINK)),
    ('http://shop.example', (_T.WEBLINK, _S.INVALID, None, False, WEB_LINK)),
    (f'https://mempool.space/address/{_ADDR}', (_T.WEBLINK, _S.INVALID, None, False, WEB_LINK)),
    (f'https://x.example/#/w?lightning={LUD01}', (_T.WEBLINK, _S.INVALID, None, False, WEB_LINK)),
    # anything else: as today — garbage is invalid; a scheme-less link with a port stays domain-like (N8); lnurlc://
    # stays invalid
    ('garbage text', (_T.UNKNOWN, _S.INVALID, None, False, 'Unknown payment identifier:\ngarbage text')),
    (f'shop.example:8443/r?lightning={LUD01}', (_T.DOMAINLIKE, _S.NEED_RESOLVE, None, False, None)),
    ('lnurlc://service.io/?q=3fc3645b439ce8e7', (_T.UNKNOWN, _S.INVALID, None, False,
                                                'Unknown payment identifier:\nlnurlc://service.io/?q=3fc3645b439ce8e7')),
)


class TestPayParseTable(ElectrumTestCase):
    """behaviour: the brief's input table (BR-566) over the real PaymentIdentifier.parse; no network is reachable from
    the parse (the network of the resolve: tests/qml/test_pay_parse_routing.py)"""

    def test_the_second_bech32_encoder_makes_luds_example(self):
        self.assertEqual(LUD01, lnurl_of(LUD01_URL))

    def test_every_row(self):
        for text, expected in PAY_PARSE_TABLE:
            with self.subTest(text=text):
                pi = PaymentIdentifier(None, text)
                self.assertEqual(expected, (pi.type, pi.state, pi.lnurl, pi.bolt11 is not None, pi.error))

    def test_a_login_pi_is_never_available(self):
        # N10: a login PI holds its URL (is_lightning() True), but it is invalid: nothing can be paid with it
        pi = PaymentIdentifier(None, _LOGIN)
        self.assertEqual((True, False, False, False), (pi.is_lightning(), pi.is_valid(), pi.is_available(),
                                                       pi.need_resolve()))


# --- Platurum, track lnurl-safety (BR-584, plan v2 D3 + check E3, N6): a LUD-08 URL is held to the kind it names ---
# The real parse and _do_resolve; only request_lnurl replaced by the literal answers below (the server's tag). Expected
# values: literals by hand (the D4 sentence of pay-parse, tests/pay_parse_inputs.py MISMATCH).
from .pay_parse_inputs import MISMATCH

_PAY_ANSWER = LNURL6Data(callback_url='https://pay.cb.example/cb', max_sendable_sat=1000, min_sendable_sat=1,
                         metadata_plaintext='coffee', comment_allowed=0)
_WITHDRAW_ANSWER = LNURL3Data(callback_url='https://svc.example/cb', k1=K1, default_description='x',
                              min_withdrawable_sat=1, max_withdrawable_sat=2)
_FAST_PAY_URL = 'https://pay.coffee.example/p?tag=payRequest&callback=https%3A%2F%2Fpay.coffee.example%2Fcb'
_BOTH_KINDS_URL = 'https://svc.example/w?tag=withdrawRequest&tag=payRequest&k1=' + K1
_OTHER_TAG_URL = 'https://svc.example/c?tag=channelRequest&k1=' + K1
_OTHER_CASE_URL = 'https://svc.example/w?tag=WithdrawRequest&k1=' + K1
_OTHER_NAME_URL = 'https://svc.example/w?Tag=withdrawRequest&k1=' + K1
_P = (_T.LNURLP, _S.LNURLP_FINALIZE, None)
_W = (_T.LNURLW, _S.LNURLW_FINALIZE, None)
_REFUSED = (_T.LNURL, _S.ERROR, MISMATCH)


class TestLud08KindIsHeld(ElectrumTestCase):
    """behaviour: (what is scanned, the server's answer) -> (kind, state, error) after the real resolve"""

    async def resolve(self, text, answer):
        asked = []

        async def request_lnurl(url):
            asked.append(url)
            return answer
        pi = PaymentIdentifier(None, text)
        with patch('electrum.payment_identifier.request_lnurl', new=request_lnurl):
            await pi._do_resolve()
        return (pi.type, pi.state, pi.error), asked

    async def check(self, rows):
        for (text, answer), (expected, url) in rows:
            with self.subTest(text=text, answer=type(answer).__name__):
                self.assertEqual((expected, [url]), await self.resolve(text, answer))

    async def test_a_fast_withdraw_link(self):
        await self.check([
            ((lnurl_of(FAST_WITHDRAW_URL), _PAY_ANSWER), (_REFUSED, FAST_WITHDRAW_URL)),                     # B1
            ((lnurl_of(FAST_WITHDRAW_URL), _WITHDRAW_ANSWER), (_W, FAST_WITHDRAW_URL)),                     # B2
            (('lightning:' + lnurl_of(FAST_WITHDRAW_URL).lower(), _PAY_ANSWER), (_REFUSED, FAST_WITHDRAW_URL)),
        ])

    async def test_a_fast_pay_link(self):
        await self.check([
            ((lnurl_of(_FAST_PAY_URL), _WITHDRAW_ANSWER), (_REFUSED, _FAST_PAY_URL)),                         # B3
            ((lnurl_of(_FAST_PAY_URL), _PAY_ANSWER), (_P, _FAST_PAY_URL)),                                   # B4
        ])

    async def test_both_kinds_named(self):
        await self.check([                                                                                  # B5
            ((lnurl_of(_BOTH_KINDS_URL), _PAY_ANSWER), (_REFUSED, _BOTH_KINDS_URL)),
            ((lnurl_of(_BOTH_KINDS_URL), _WITHDRAW_ANSWER), (_REFUSED, _BOTH_KINDS_URL)),
        ])

    async def test_carried_by_bip21_and_a_web_link(self):
        w = lnurl_of(FAST_WITHDRAW_URL)
        await self.check([                                                                                  # B6
            ((f'bitcoin:{_ADDR}?amount=0.001&lightning={w}', _PAY_ANSWER), (_REFUSED, FAST_WITHDRAW_URL)),
            ((f'https://shop.example/r?lightning={w}', _PAY_ANSWER), (_REFUSED, FAST_WITHDRAW_URL)),
        ])

    async def test_a_lud17_scheme_wins_over_its_tag(self):
        url = 'https://svc.example/w?tag=payRequest'
        await self.check([                                                                                  # B7
            (('lnurlw://svc.example/w?tag=payRequest', _WITHDRAW_ANSWER), (_W, url)),
            (('lnurlw://svc.example/w?tag=payRequest', _PAY_ANSWER), (_REFUSED, url)),
        ])

    async def test_no_kind_named_the_server_decides(self):
        await self.check([
            ((lnurl_of(_OTHER_CASE_URL), _PAY_ANSWER), (_P, _OTHER_CASE_URL)),                                # B8
            ((lnurl_of(_OTHER_NAME_URL), _PAY_ANSWER), (_P, _OTHER_NAME_URL)),                       # review A-F2
            ((lnurl_of(_OTHER_TAG_URL), _PAY_ANSWER), (_P, _OTHER_TAG_URL)),
            ((lnurl_of(_OTHER_TAG_URL), _WITHDRAW_ANSWER), (_W, _OTHER_TAG_URL)),
            ((lnurl_of(PAY_URL), _WITHDRAW_ANSWER), (_W, PAY_URL)),
        ])

    def test_a_url_that_cannot_be_split_is_parsed_as_before(self):
        # B9, check E3: no exception escapes the parse; the link waits for its resolve, as at the base
        url = 'https://[x/w?tag=payRequest'
        pi = PaymentIdentifier(None, lnurl_of(url))
        self.assertEqual((_T.LNURL, _S.NEED_RESOLVE, url, False, None),
                         (pi.type, pi.state, pi.lnurl, pi.bolt11 is not None, pi.error))


# ---------------------------------------------------------------------------------------------------------------------
# Platurum, track bolt12-offer (board item BR-616, plan v2 Р1-Р3 + checks E6, N7): an offer typed, pasted, scanned or
# carried by BIP21 `lno=`. Expected values are literals written here by hand: the sentences of plan v2 Р2 (English),
# the amounts of the URIs, the types and states. The offers are made here (an issuer key, no paths), mainnet as the
# class; the one of another network gets its chains written past the constructor's check.

_RUSTY_ADDR = '1RustyRX2oai4EYYDpQGWvEL62BBGqN9T'


def _issuer_id() -> bytes:
    from electrum_ecc import ECPrivkey
    return ECPrivkey(bytes([1]) * 32).get_public_key_bytes()


def _offer(**fields) -> str:
    from electrum.bolt12 import BOLT12Offer
    chains = fields.pop('chains', None)
    o = BOLT12Offer(offer_issuer_id=_issuer_id(), **fields)
    if chains is not None:
        object.__setattr__(o, 'offer_chains', chains)   # past __post_init__ (another network)
    return o.encode(as_bech32=True)


class TestBolt12OfferIdentifier(ElectrumTestCase):

    def setUp(self):
        super().setUp()
        self.config = SimpleConfig({'electrum_path': self.electrum_path, 'decimal_point': 5})
        self.wallet2_path = os.path.join(self.electrum_path, 'somewallet2')

    def test_other_prefixes_are_no_offer(self):
        # N4 (BR-610): the same data under the prefix of an invoice or an invoice request is not an offer
        offer = _offer(offer_amount=12000, offer_description='coffee')
        for text in ('lni1' + offer[4:], 'lnr1' + offer[4:], 'lightning:lni1' + offer[4:]):
            pi = PaymentIdentifier(None, text)
            self.assertNotEqual(PaymentIdentifierType.BOLT12_OFFER, pi.type)
            self.assertEqual(PaymentIdentifierState.INVALID, pi.state)
            self.assertTrue(pi.error.startswith('Unknown payment identifier'), pi.error)

    def test_an_offer_the_wallet_can_pay(self):
        offer = _offer(offer_amount=12000, offer_description='coffee', offer_quantity_max=5)
        for text in (offer, f'lightning:{offer}', offer.upper()):
            pi = PaymentIdentifier(None, text)
            self.assertEqual((PaymentIdentifierType.BOLT12_OFFER, PaymentIdentifierState.BOLT12_OFFER_FINALIZE, None),
                             (pi.type, pi.state, pi.error))
            self.assertEqual((12000, 5), (pi.bolt12_offer.offer_amount, pi.bolt12_offer.offer_quantity_max))
            self.assertTrue(pi.is_lightning())
            self.assertFalse(pi.is_onchain())

    def test_refused_offers_say_why(self):
        cases = [
            (_offer(offer_amount=12000, offer_description='old', offer_absolute_expiry=1_000_000_000),
             'This offer has expired.'),
            (_offer(offer_amount=500, offer_description='five dollars', offer_currency='USD'),
             'The app cannot pay this offer: its price is set in a currency, not as an amount of bitcoin.'),
            (_offer(offer_amount=500, offer_description='btc as a currency', offer_currency='BTC'),
             'The app cannot pay this offer: its price is set in a currency, not as an amount of bitcoin.'),
            (_offer(offer_description='testnet', chains=[bytes.fromhex(
                '43497fd7f826957108f4a30fd9cec3aeba79972084e90ead01ea330900000000')]),
             'This offer is for another Bitcoin network than this wallet.'),
            (_offer(offer_description='cut')[:-7], 'This offer is damaged and cannot be read.'),
        ]
        for text, sentence in cases:
            pi = PaymentIdentifier(None, text)
            self.assertEqual((PaymentIdentifierType.BOLT12_OFFER, PaymentIdentifierState.INVALID, sentence, None),
                             (pi.type, pi.state, pi.error, pi.bolt12_offer), text)

    def test_an_offer_split_by_plus_and_a_line_break(self):
        # N7: the offer goes first through the multiline parse, whose error is not the offer's
        offer = _offer(offer_amount=12000, offer_description='coffee')
        pi = PaymentIdentifier(None, offer[:40] + '+\n' + offer[40:])
        self.assertEqual((PaymentIdentifierType.BOLT12_OFFER, PaymentIdentifierState.BOLT12_OFFER_FINALIZE, None),
                         (pi.type, pi.state, pi.error))

    def test_bip21_lno(self):
        fixed = _offer(offer_amount=12000, offer_description='coffee')
        free = _offer(offer_description='tips')
        expired = _offer(offer_amount=12000, offer_description='old', offer_absolute_expiry=1_000_000_000)
        # the offer alone
        pi = PaymentIdentifier(None, f'bitcoin:?lno={fixed}')
        self.assertEqual((PaymentIdentifierType.BOLT12_OFFER, PaymentIdentifierState.BOLT12_OFFER_FINALIZE, 12000),
                         (pi.type, pi.state, pi.bolt12_offer.offer_amount))
        pi = PaymentIdentifier(None, f'bitcoin:?amount=0.00002500&lno={free}')
        self.assertEqual((PaymentIdentifierType.BOLT12_OFFER, 2500, None),
                         (pi.type, pi.bip21.get('amount'), pi.bolt12_offer.offer_amount))
        # with an address: the URI, carrying the offer
        pi = PaymentIdentifier(None, f'bitcoin:{_RUSTY_ADDR}?lno={fixed}')
        self.assertEqual((PaymentIdentifierType.BIP21, PaymentIdentifierState.AVAILABLE, 12000),
                         (pi.type, pi.state, pi.bolt12_offer.offer_amount))
        # the URI's amount and the offer's: within 1 sat (12 and 13 sat) or refused (14 sat, 0.0001 BTC)
        for amount, ok in (('0.00000012', True), ('0.00000013', True), ('0.00000014', False), ('0.0001', False)):
            pi = PaymentIdentifier(None, f'bitcoin:{_RUSTY_ADDR}?amount={amount}&lno={fixed}')
            if ok:
                self.assertEqual((PaymentIdentifierState.AVAILABLE, 12000), (pi.state, pi.bolt12_offer.offer_amount))
            else:
                self.assertEqual((PaymentIdentifierState.INVALID, "Error parsing URI:\nInconsistent lno field in bip21: amount"),
                                 (pi.state, pi.error), amount)
        # an offer the wallet cannot pay: on-chain with an address, the refusal without one
        pi = PaymentIdentifier(None, f'bitcoin:{_RUSTY_ADDR}?amount=0.001&lno={expired}')
        self.assertEqual((PaymentIdentifierType.BIP21, PaymentIdentifierState.AVAILABLE, None, None),
                         (pi.type, pi.state, pi.bolt12_offer, pi.error))
        pi = PaymentIdentifier(None, f'bitcoin:?lno={expired}')
        self.assertEqual((PaymentIdentifierType.BOLT12_OFFER, PaymentIdentifierState.INVALID, 'This offer has expired.'),
                         (pi.type, pi.state, pi.error))

    def test_bip21_lightning_invoice_wins_over_lno(self):
        offer = _offer(offer_description='tips')
        b11 = 'lnbc1ps9zprzpp5qqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqqqsyqcyq5rqwzqfqypqsp5zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zygsdqq9qypqszpyrpe4tym8d3q87d43cgdhhlsrt78epu7u99mkzttmt2wtsx0304rrw50addkryfrd3vn3zy467vxwlmf4uz7yvntuwjr2hqjl9lw5cqwtp2dy'
        pi = PaymentIdentifier(None, f'bitcoin:{_RUSTY_ADDR}?lightning={b11}&lno={offer}')
        self.assertEqual((PaymentIdentifierType.BIP21, True, None),
                         (pi.type, pi.bolt11 is not None, pi.bolt12_offer))

    def test_an_offer_in_a_web_link_is_not_taken(self):
        offer = _offer(offer_description='tips')
        pi = PaymentIdentifier(None, f'https://shop.example/r?lightning={offer}')
        self.assertEqual((PaymentIdentifierState.INVALID, None), (pi.state, pi.bolt12_offer))
        self.assertTrue(pi.error.startswith('Unknown payment identifier'), pi.error)

    async def test_bip21_with_an_address_and_lno_pays_on_chain_on_the_desktop(self):
        # E6: is_lightning() counts the offer only for an offer itself; the desktop's Send tab gets an on-chain invoice
        text = 'bitter grass shiver impose acquire brush forget axis eager alone wine silver'
        wallet2 = restore_wallet_from_text__for_unittest(text, path=self.wallet2_path, config=self.config)['wallet']
        pi = PaymentIdentifier(None, f'bitcoin:{_RUSTY_ADDR}?amount=0.00001&lno={_offer(offer_description="tips")}')
        self.assertFalse(pi.is_lightning())
        invoice = invoice_from_payment_identifier(pi, wallet2, 1000)
        self.assertEqual((False, 1000 * 1000, _RUSTY_ADDR),
                         (invoice.is_lightning(), invoice.amount_msat, invoice.outputs[0].address))

    def test_the_desktop_refuses_to_finalize_an_offer(self):
        pi = PaymentIdentifier(None, _offer(offer_amount=12000, offer_description='coffee'))
        seen = []
        pi.finalize(amount_sat=12, on_finished=seen.append)
        self.assertEqual(([pi], PaymentIdentifierState.ERROR, 'Paying BOLT12 offers is not supported on the desktop yet.'),
                         (seen, pi.state, pi.error))

    def test_bip21_with_an_address_and_lno_keeps_its_own_fields(self):
        # fix round 1, A2 = B-F3: a URI with an address that carries an offer is the URI on the desktop's Send tab —
        # its label and address, its amount, its message (not the offer's issuer, amount and description); an offer
        # itself keeps the offer's (upstream 23)
        offer = _offer(offer_amount=12000, offer_description='coffee', offer_issuer='Mallory')
        uri = PaymentIdentifier(None, f'bitcoin:{_RUSTY_ADDR}?amount=0.00000012&label=Shop&message=Order1&lno={offer}')
        alone = PaymentIdentifier(None, offer)
        from decimal import Decimal
        self.assertEqual([(f'Shop <{_RUSTY_ADDR}>', 12, 'Order1'), ('Mallory', Decimal('12'), 'coffee')],
                         [(f.recipient, f.amount, f.description)
                          for f in (uri.get_fields_for_GUI(), alone.get_fields_for_GUI())])

    def test_an_expired_bip21_uri_with_lno_is_expired(self):
        # fix round 1, A2 = B-F3: the URI's own expiry rules a URI with an address that carries an offer: one made at
        # 1 000 000 000 for 60 s has expired; one made now for an hour has not
        import time
        offer = _offer(offer_description='tips')
        old = PaymentIdentifier(None, f'bitcoin:{_RUSTY_ADDR}?amount=0.00001&time=1000000000&exp=60&lno={offer}')
        new = PaymentIdentifier(None, f'bitcoin:{_RUSTY_ADDR}?amount=0.00001&time={int(time.time())}&exp=3600&lno={offer}')
        self.assertEqual((PaymentIdentifierType.BIP21, True, False), (old.type, old.has_expired(), new.has_expired()))

    def test_the_desktop_never_saves_an_offer(self):
        # fix round 1, B-F2: the desktop's Send tab leaves «Save» off for an offer (it would save no invoice: the
        # assertion of invoice_from_payment_identifier), alone or as `bitcoin:?lno=`; a URI with an address and `lno=`
        # is saved as the on-chain invoice it pays (E6), as a plain URI is. SendTab.update_fields over a stand-in tab
        # (its widgets mocks; a Lightning wallet), the PaymentIdentifier real
        from unittest import mock
        from electrum.gui.qt.send_tab import SendTab
        offer = _offer(offer_amount=12000, offer_description='coffee')
        got = {}
        for name, text in (('offer', offer), ('bitcoin:?lno=', f'bitcoin:?lno={offer}'),
                           ('address and lno', f'bitcoin:{_RUSTY_ADDR}?amount=0.00000012&lno={offer}'),
                           ('address', f'bitcoin:{_RUSTY_ADDR}?amount=0.00000012')):
            tab = mock.MagicMock()
            tab.payto_e.payment_identifier = PaymentIdentifier(None, text)
            tab.wallet.has_lightning.return_value = True
            tab.amount_e.text.return_value = ''
            tab._is_pi_usable = lambda pi, tab=tab: SendTab._is_pi_usable(tab, pi)
            SendTab.update_fields(tab)
            got[name] = [c.args for c in tab.save_button.setEnabled.call_args_list]
        self.assertEqual({'offer': [(False,)], 'bitcoin:?lno=': [(False,)], 'address and lno': [(True,)],
                          'address': [(True,)]}, got)
