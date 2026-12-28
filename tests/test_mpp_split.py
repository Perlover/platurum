import random
from unittest import mock

import electrum.mpp_split as mpp_split  # side effect for PART_PENALTY
from electrum.lnutil import NoPathFound

from . import ElectrumTestCase

PART_PENALTY = mpp_split.PART_PENALTY


class TestMppSplit(ElectrumTestCase):
    def setUp(self):
        super().setUp()
        # to make tests reproducible:
        random.seed(0)
        # key tuple denotes (channel_id, node_id)
        self.channels_with_funds = {
            (b"0", b"0"): (1_000_000_000, 3),
            (b"1", b"1"): (500_000_000, 2),
            (b"2", b"0"): (302_000_000, 2),
            (b"3", b"2"): (101_000_000, 1),
        }

    def tearDown(self):
        super().tearDown()
        # undo side effect
        mpp_split.PART_PENALTY = PART_PENALTY

    def test_suggest_splits(self):
        with self.subTest(msg="do a payment with the maximal amount spendable over a single channel"):
            splits = mpp_split.suggest_splits(1_000_000_000, self.channels_with_funds, exclude_single_part_payments=True)
            self.assertEqual({
                (b"0", b"0"): [671_020_676],
                (b"1", b"1"): [328_979_324]},
                splits[0].config
            )

        with self.subTest(msg="payment amount that does not require to be split"):
            splits = mpp_split.suggest_splits(50_000_000, self.channels_with_funds, exclude_single_part_payments=False)
            self.assertEqual({(b"0", b"0"): [50_000_000]}, splits[0].config)
            self.assertEqual({(b"1", b"1"): [50_000_000]}, splits[1].config)
            self.assertEqual({(b"2", b"0"): [50_000_000]}, splits[2].config)
            self.assertEqual({(b"3", b"2"): [50_000_000]}, splits[3].config)
            self.assertEqual(2, splits[4].config.number_parts())

        with self.subTest(msg="do a payment with a larger amount than what is supported by a single channel"):
            splits = mpp_split.suggest_splits(1_100_000_000, self.channels_with_funds, exclude_single_part_payments=False)
            self.assertEqual(2, splits[0].config.number_parts())

        with self.subTest(msg="do a payment with the maximal amount spendable over all channels"):
            splits = mpp_split.suggest_splits(
                sum([x[0] for x in self.channels_with_funds.values()]), self.channels_with_funds, exclude_single_part_payments=True)
            self.assertEqual({
                (b"0", b"0"): [1_000_000_000],
                (b"1", b"1"): [500_000_000],
                (b"2", b"0"): [302_000_000],
                (b"3", b"2"): [101_000_000]},
                splits[0].config
            )

        with self.subTest(msg="do a payment with the amount supported by all channels"):
            splits = mpp_split.suggest_splits(101_000_000, self.channels_with_funds, exclude_single_part_payments=False)
            for split in splits[:3]:
                self.assertEqual(1, split.config.number_nonzero_channels())
            # due to exhaustion of the smallest channel, the algorithm favors
            # a splitting of the parts into two
            self.assertEqual(2, splits[4].config.number_parts())

        with self.subTest(msg="no htlc slots available"):
            channels = self.channels_with_funds.copy()
            # set all available slots to 0
            for chan, (amount, _slots) in channels.items():
                channels[chan] = (amount, 0)
            with self.assertRaises(NoPathFound):
                mpp_split.suggest_splits(20_000_000, channels, exclude_single_part_payments=False)

        with self.subTest(msg="only one channel can add htlcs"):
            channels = self.channels_with_funds.copy()
            # set all available slots to 0 except for the first channel
            for chan, (amount, _slots) in channels.items():
                if chan != (b"0", b"0"):
                    channels[chan] = (amount, 0)
            splits = mpp_split.suggest_splits(1_000_000_000, channels, exclude_single_part_payments=True)
            for split in splits:
                # check that the whole amount has been split on this channel
                self.assertEqual(sum(split.config[(b"0", b"0")]), 1_000_000_000)

        with self.subTest(msg="test exclude single channel splits"):
            splits = mpp_split.suggest_splits(1_000_000_000, self.channels_with_funds, exclude_single_channel_splits=True)
            for split in splits:
                for channel_split in split.config.values():
                    assert len(channel_split) <= 1, split

    def test_send_to_single_node(self):
        splits = mpp_split.suggest_splits(1_000_000_000, self.channels_with_funds, exclude_single_part_payments=False, exclude_multinode_payments=True)
        for split in splits:
            assert split.config.number_nonzero_nodes() == 1

    def test_saturation(self):
        """Split configurations which spend the full amount in a channel should be avoided."""
        channels_with_funds = {
            (b"0", b"0"): (159_799_733_076, 1),
            (b"1", b"1"): (499_986_152_000, 1)
        }
        splits = mpp_split.suggest_splits(600_000_000_000, channels_with_funds, exclude_single_part_payments=True)

        uses_full_amount = False
        for c, a in splits[0].config.items():
            if a == channels_with_funds[c]:
                uses_full_amount |= True

        self.assertFalse(uses_full_amount)

    def test_payment_below_min_part_size(self):
        amount = mpp_split.MIN_PART_SIZE_MSAT // 2
        splits = mpp_split.suggest_splits(amount, self.channels_with_funds, exclude_single_part_payments=False)
        # we only get four configurations that end up spending the full amount
        # in a single channel
        self.assertEqual(4, len(splits))

    def test_suggest_part_penalty(self):
        """Test is mainly for documentation purposes.
        Decreasing the part penalty from 1.0 towards 0.0 leads to an increase
        in the number of parts a payment is split. A configuration which has
        about equally distributed amounts will result."""
        with self.subTest(msg="split payments with intermediate part penalty"):
            mpp_split.PART_PENALTY = 1.0
            splits = mpp_split.suggest_splits(1_100_000_000, self.channels_with_funds)
            self.assertEqual(2, splits[0].config.number_parts())

        with self.subTest(msg="split payments with intermediate part penalty"):
            mpp_split.PART_PENALTY = 0.3
            splits = mpp_split.suggest_splits(1_100_000_000, self.channels_with_funds)
            self.assertEqual(4, splits[0].config.number_parts())

        with self.subTest(msg="split payments with no part penalty"):
            mpp_split.PART_PENALTY = 0.0
            splits = mpp_split.suggest_splits(1_100_000_000, self.channels_with_funds)
            self.assertEqual(5, splits[0].config.number_parts())

    def test_suggest_splits_single_channel(self):
        channels_with_funds = {
            (b"0", b"0"): (1_000_000_000, 3),
        }
        with self.subTest(msg="do a payment with the maximal amount spendable on a single channel"):
            splits = mpp_split.suggest_splits(1_000_000_000, channels_with_funds, exclude_single_part_payments=False)
            self.assertEqual(1, len(splits[0].config[(b"0", b"0")]))
            self.assertEqual({(b"0", b"0"): [1_000_000_000]}, splits[0].config)

        with self.subTest(msg="test sending an amount greater than what we have available"):
            self.assertRaises(NoPathFound, mpp_split.suggest_splits, *(1_100_000_000, channels_with_funds))

        with self.subTest(msg="test sending a large amount over a single channel in chunks"):
            mpp_split.PART_PENALTY = 0.5
            splits = mpp_split.suggest_splits(1_000_000_000, channels_with_funds, exclude_single_part_payments=False)
            self.assertEqual(2, len(splits[0].config[(b"0", b"0")]))

        with self.subTest(msg="test sending a large amount over a single channel in chunks"):
            mpp_split.PART_PENALTY = 0.3
            splits = mpp_split.suggest_splits(1_000_000_000, channels_with_funds, exclude_single_part_payments=False)
            self.assertEqual(3, len(splits[0].config[(b"0", b"0")]))
        with self.subTest(msg="exclude all single channel splits"):
            mpp_split.PART_PENALTY = 0.3
            splits = mpp_split.suggest_splits(1_000_000_000, channels_with_funds, exclude_single_channel_splits=True)
            self.assertEqual(1, len(splits[0].config[(b"0", b"0")]))


MAX_DRAWS = 2_000  # many times more than any call of these cells needs


class TooManyDraws(Exception): pass


def _split_before(total_amount: int, num_parts: int) -> list:
    """split_amount_normal as it was at 4256de58e, written out here to compare with (it ends for total_amount >= num_parts)"""
    parts = []
    avg_amount = total_amount / num_parts
    while total_amount - sum(parts) > avg_amount:
        amount_to_add = int(abs(random.gauss(avg_amount, 0.3 * avg_amount)))
        if sum(parts) + amount_to_add < total_amount:
            parts.append(amount_to_add)
    parts.append(total_amount - sum(parts))
    return parts


class TestSplitOfSmallAmounts(ElectrumTestCase):
    """Platurum (BR-790, track pay-stuck)"""
    CHANNELS = {
        (b"0", b"0"): (1_000_000_000, 3),
        (b"1", b"1"): (500_000_000, 2),
        (b"2", b"0"): (302_000_000, 2),
        (b"3", b"2"): (101_000_000, 1),
    }

    def setUp(self):
        super().setUp()
        # a split that does not end becomes an error: every turn of its loop draws once
        orig, self.draws = random.gauss, 0

        def gauss(mu, sigma):
            self.draws += 1
            if self.draws > MAX_DRAWS:
                raise TooManyDraws()
            return orig(mu, sigma)
        patcher = mock.patch.object(random, 'gauss', gauss)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _split(self, f, *args, seed: int, **kwargs):
        """(what f returned, or that it did not end; what the random numbers give next, which tells their state)"""
        self.draws = 0
        random.seed(seed)
        try:
            result = f(*args, **kwargs)
            return result, (random.getstate()[2], random.getrandbits(64))
        except TooManyDraws:
            return 'endless', None

    def test_fewer_msat_than_parts_is_one_part(self):
        for total, num_parts in ((1, 2), (1, 3), (1, 4), (2, 3), (2, 4), (3, 4)):
            with self.subTest(total=total, num_parts=num_parts):
                self.assertEqual([total], self._split(mpp_split.split_amount_normal, total, num_parts, seed=0)[0])

    def test_small_amounts_go_in_one_part(self):
        """1 to 12 msat, far below MIN_PART_SIZE_MSAT: every configuration is the whole amount over one channel, also when a
        split was asked for"""
        for amount in range(1, 13):
            for exclude_single in (False, True):
                for seed in range(5):
                    with self.subTest(amount=amount, exclude_single=exclude_single, seed=seed):
                        splits, _ = self._split(mpp_split.suggest_splits, amount, self.CHANNELS, seed=seed,
                                                exclude_single_part_payments=exclude_single)
                        self.assertNotEqual('endless', splits)
                        self.assertNotEqual([], splits)
                        for split in splits:
                            self.assertEqual([[amount]], list(split.config.values()))

    def test_the_parts_add_up_and_none_is_zero(self):
        for amount in (1, 2, 3, 4, 5, 999, 19_999_999, 20_000_001, 70_000_003, 1_100_000_001, 1_903_000_000):
            for seed in range(10):
                with self.subTest(amount=amount, seed=seed):
                    splits, _ = self._split(mpp_split.suggest_splits, amount, self.CHANNELS, seed=seed)
                    self.assertNotEqual('endless', splits)
                    self.assertNotEqual([], splits)
                    for split in splits:
                        parts = [part for parts in split.config.values() for part in parts]
                        self.assertEqual(amount, sum(parts))
                        self.assertEqual([], [part for part in parts if part < 1])

    def test_amounts_that_could_be_split_are_split_as_before_draw_for_draw(self):
        for total in (1, 2, 3, 4, 5, 6, 7, 100, 1000, 10_000_000, 70_000_003, 1_100_000_001):
            for num_parts in range(1, min(total, 4) + 1):
                for seed in range(10):
                    with self.subTest(total=total, num_parts=num_parts, seed=seed):
                        self.assertEqual(self._split(_split_before, total, num_parts, seed=seed),
                                         self._split(mpp_split.split_amount_normal, total, num_parts, seed=seed))
        for amount in (4, 5, 1000, 20_000_001, 70_000_003, 1_100_000_001):
            for seed in range(10):
                with self.subTest(amount=amount, seed=seed):
                    now = self._split(mpp_split.suggest_splits, amount, self.CHANNELS, seed=seed)
                    with mock.patch.object(mpp_split, 'split_amount_normal', _split_before):
                        before = self._split(mpp_split.suggest_splits, amount, self.CHANNELS, seed=seed)
                    self.assertNotEqual('endless', now[0])
                    self.assertEqual(before, now)
