"""Platurum, BR-493 (brief ui-batch-110a item 4): what the channel-open refusal shows of a node's own words, and the
next step of the plain refusal (T1).

Behaviour, over the real electrum.lnpeer functions (peer_text_for_user -> refusal_text, as ChannelOpeningRefused builds
its text), in English (the app's source language):
- a text the screen can hold whole (the item's long CLN answer among them) is shown whole: its reason, at its end,
  is on the screen;
- a longer one is bounded — never an unbounded wall — and keeps its END, where CLN names the reason: its start, «…»,
  its end. The expected texts are built here by hand from the rule of the brief's decision (the start, «…», the last
  120 characters, 300 in all), never from the module's constants;
- BR-523 (brief batch-111a item 1): the start and the end are cut at a space, so neither the start ends nor the end
  begins inside a word or a number; a part with no space keeps the cut at the character;
- the plain refusal names one next step.
"""
import unittest

from electrum import lnpeer

T1 = 'The node refused to open the channel. Try another node, or try this one again later.'
T2 = ('The node refused to open the channel: it accepts only larger channels. '
      'Try a larger amount or another node.')
REPLY = '\n\nThe node\'s reply: “{}”'
# the item's case (BR-493, the screen `after-long-cln-ru` of track min-funding-50k): CLN names its reason at the end
CLN = ('You gave bad parameters: channel capacity with funding 200000sat, reserves 2000sat/2000sat, '
       'max_htlc_value_in_flight_msat is 200000000msat, htlc_minimum_msat is 0msat, max_accepted_htlcs is 30, '
       'to_self_delay is 1008/144, channel capacity is 195000sat, which is below 250000sat')


def shown(node_words: bytes, funding_sat: int = 200_000) -> str:
    peer_text = lnpeer.peer_text_for_user(node_words)
    return lnpeer.refusal_text(peer_text, lnpeer.peer_wants_larger_channel(peer_text, funding_sat))


class TestTheNodesWordsShown(unittest.TestCase):

    def test_the_items_cln_answer_is_shown_whole_with_its_reason(self):
        self.assertEqual(276, len(CLN))  # the fixture: longer than the 200 shown before BR-493
        self.assertEqual(T2 + REPLY.format(CLN), shown(CLN.encode()))

    def test_a_text_of_300_characters_is_shown_whole(self):
        text = 'a' * 150 + ' ' + 'b' * 149
        self.assertEqual(300, len(text))
        self.assertEqual(T1 + REPLY.format(text), shown(text.encode()))

    def test_a_longer_text_keeps_its_start_and_its_end(self):
        # 400 characters: the first 179, «…», the last 120 (179 + 1 + 120 = 300)
        text = 'a' * 179 + 'b' * 101 + 'c' * 120
        self.assertEqual(T1 + REPLY.format('a' * 179 + '…' + 'c' * 120), shown(text.encode()))
        text = 'a' * 179 + 'b' * 2 + 'c' * 120  # 301: one over — the two middle characters give way to «…»
        self.assertEqual(T1 + REPLY.format('a' * 179 + '…' + 'c' * 120), shown(text.encode()))

    def test_a_long_cln_answer_keeps_its_reason(self):
        # the item's answer behind a long preamble of the node (the classifier reads up to 500 characters)
        preamble = 'Rejecting the open_channel request of the peer after checking its parameters against our policy: '
        text = preamble + CLN
        self.assertEqual(373, len(text))
        # cut at a space (BR-523): the start loses «2000sat» of «2000sat/2000sat», the end loses «t» of «…msat is»
        self.assertEqual(T2 + REPLY.format(
            'Rejecting the open_channel request of the peer after checking its parameters against our policy: '
            'You gave bad parameters: channel capacity with funding 200000sat, reserves'
            '…'
            'is 0msat, max_accepted_htlcs is 30, to_self_delay is 1008/144, channel capacity is 195000sat, which is '
            'below 250000sat'), shown(text.encode()))
        # and the last 120 characters of the answer are where its reason is
        self.assertEqual('t is 0msat, max_accepted_htlcs is 30, to_self_delay is 1008/144, channel capacity is '
                         '195000sat, which is below 250000sat', CLN[-120:])


class TestTheCutIsAtASpace(unittest.TestCase):
    """BR-523: the start and the end of a long reply are cut at a space, never inside a word or a number — «…95000sat»
    out of «195000sat» would read as a smaller amount. The texts are built so that the cut by character falls inside
    the number; the expected texts are written by hand."""

    def test_the_end_never_starts_inside_the_amount(self):
        # the end by character (its last 120) would start at «95000sat»: the «1» of «195000sat» is the 121st character
        # from the end
        text = ('Bad parameters ' + 'word ' * 50 + 'capacity is 195000sat, which is below 250000sat'
                + ' ' + 'z' * 13 + ' ' + 'x' * 71)
        self.assertEqual(398, len(text))
        self.assertEqual('1', text[-121])
        got = lnpeer.peer_text_shown(text)
        self.assertEqual('Bad parameters ' + 'word ' * 32 + 'word' + '…' + 'which is below 250000sat ' + 'z' * 13
                         + ' ' + 'x' * 71, got)
        self.assertNotIn('95000sat', got)

    def test_the_start_never_ends_inside_the_amount(self):
        # the start by character (its first 179) would end at «1950» of «195000sat»; the end by character starts at
        # a space after a whole «w» — it loses only that space
        text = 'y' * 165 + ' capacity 195000sat, which is below 250000sat' + ' w' * 70
        self.assertEqual(350, len(text))
        self.assertEqual('1950', text[175:179])
        self.assertEqual(' w' * 60, text[-120:])
        self.assertEqual('y' * 165 + ' capacity' + '…' + 'w' + ' w' * 59, lnpeer.peer_text_shown(text))

    def test_a_cut_at_a_space_drops_nothing_more(self):
        # the cut by character falls exactly at a space on both sides: no word is dropped
        text = 'h' * 179 + ' ' + 'm' * 99 + ' ' + 't' * 120
        self.assertEqual(400, len(text))
        self.assertEqual(' ', text[179])
        self.assertEqual(' ', text[-121])
        self.assertEqual('h' * 179 + '…' + 't' * 120, lnpeer.peer_text_shown(text))

    def test_no_space_in_the_window_keeps_the_cut_by_character(self):
        # the brief: a reply with no space where it is cut keeps today's cut (the first 179, «…», the last 120)
        text = 'a' * 179 + 'b' * 101 + 'c' * 120
        self.assertEqual('a' * 179 + '…' + 'c' * 120, lnpeer.peer_text_shown(text))

    def test_never_longer_than_300(self):
        for n in range(301, 501, 7):
            for step in (1, 2, 5, 9, 40):
                text = ''.join(' ' if i % step == step - 1 else 'q' for i in range(n))
                with self.subTest(n=n, step=step):
                    self.assertLessEqual(len(lnpeer.peer_text_shown(text)), 300)


class TestThePlainRefusal(unittest.TestCase):

    def test_t1_names_the_next_step(self):
        self.assertEqual(T1, shown(b''))
        self.assertEqual(T1 + REPLY.format('internal error 42'), shown(b'internal error 42'))

    def test_the_refusal_error_carries_it(self):
        e = lnpeer.ChannelOpeningRefused(peer_text='internal error 42', wants_larger=False, kind='error')
        self.assertEqual(T1 + REPLY.format('internal error 42'), str(e))


if __name__ == '__main__':
    unittest.main()
