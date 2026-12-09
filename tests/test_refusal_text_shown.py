"""Platurum, BR-493 (brief ui-batch-110a item 4): what the channel-open refusal shows of a node's own words, and the
next step of the plain refusal (T1).

Behaviour, over the real electrum.lnpeer functions (peer_text_for_user -> refusal_text, as ChannelOpeningRefused builds
its text), in English (the app's source language):
- a text the screen can hold whole (the item's long CLN answer among them) is shown whole: its reason, at its end,
  is on the screen;
- a longer one is bounded — never an unbounded wall — and keeps its END, where CLN names the reason: its start, «…»,
  its end. The expected texts are built here by hand from the rule of the brief's decision (the start, «…», the last
  120 characters, 300 in all), never from the module's constants;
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
        self.assertEqual(T2 + REPLY.format(text[:179] + '…' + CLN[-120:]), shown(text.encode()))
        # and the last 120 characters of the answer are where its reason is
        self.assertEqual('t is 0msat, max_accepted_htlcs is 30, to_self_delay is 1008/144, channel capacity is '
                         '195000sat, which is below 250000sat', CLN[-120:])


class TestThePlainRefusal(unittest.TestCase):

    def test_t1_names_the_next_step(self):
        self.assertEqual(T1, shown(b''))
        self.assertEqual(T1 + REPLY.format('internal error 42'), shown(b'internal error 42'))

    def test_the_refusal_error_carries_it(self):
        e = lnpeer.ChannelOpeningRefused(peer_text='internal error 42', wants_larger=False, kind='error')
        self.assertEqual(T1 + REPLY.format('internal error 42'), str(e))


if __name__ == '__main__':
    unittest.main()
