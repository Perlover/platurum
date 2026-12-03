"""Platurum, BR-398 (audit A-10; track light-audit-small): the card «Changes waiting to be saved» (state 5 of
backup_state) speaks of the place that matters, not of the first unsaved one.

Behaviour: the real backup_state over hand-made stores (file places, no cloud), its card read as the person sees it —
the number, the lines, the buttons. Every expected text is written here by hand from the brief's acceptance (existing
strings of the card), never taken from the code under test.
- TestRefusalThenStop: a place with a refusal (no_access, gone, unreadable, other_node) stored before a place with a
  stop (second_device; state_ahead with its node) — the card shows the stop's warning and the stopped place, and no
  «Save now»; the same with the refusal stored after the stop.
- TestRefusalThenPlainPlace: a refusal before a place without an error — the card names the place without the error,
  with today's «will retry» text and «Save now».
- TestLockedStaysFirst: a locked wallet, or a place waiting for the unlock, keeps the unlock text.
- TestUnchanged (controls, green before and after): places without errors, a lone stopped place, a lone place without
  an error, a stop before a refusal.
- TestNoRefusedPlaceOnTheCard: every pair and triple of error kinds (with and without a place written outside the
  phone): whenever the card is state 5, the place it names has no refusal, and the first stopped place or place waiting
  for the unlock, when there is one, is the one named.
"""
import itertools
import unittest

from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml.qechannelbackup import Package, backup_state

H = bytes.fromhex('aa' * 32)
S = bytes.fromhex('bb' * 32)
CID = bytes.fromhex('cc' * 32)
NODE = bytes.fromhex('02' + '33' * 32)

# the package: one channel of this wallet (no incoming channel, so never state 2), the states known
PKG = Package(H, frozenset([CID]), frozenset(), frozenset([CID]), 1, static_hash=S, states={})

REFUSALS = ('no_access', 'gone', 'unreadable', 'other_node')   # by hand: the kinds the wallet does not retry
STOPS = ('second_device', 'diverged', 'state_ahead', 'state_conflict')

SECOND_DEVICE_B = ('Another device with this wallet writes to b.txt. Nothing is overwritten. Its channels can be added '
                   'with “Get your Lightning funds back”.')
AHEAD_B = ('b.txt holds a newer state of the channel with Kestrel than this phone has. Nothing is overwritten. Do not '
           'force-close the channel from this phone: ask the node to close it.')
NEW_CHANNEL = 'A new channel is not in the backup yet. The wallet will retry by itself.'
UNLOCK = 'The wallet is not unlocked yet: the backup is written once it is.'
SAVE_NOW = [{'action': 'savenow', 'text': 'Save now'}]


def place(pid, name, error=None, **kw):
    return dict(cbm.PLACE_DEFAULTS, id=pid, kind='file', name=name, error=error, **kw)


def card(*places, locked=False, verified=()):
    return backup_state(dict(cbm.default_store(), places=list(places)), PKG, nokeys=False, verified=set(verified),
                        locked=locked, node_alias=lambda c: 'Peer', now=1_000_000, node_name=lambda n: 'Kestrel')


def stopped_b(kind):
    if kind == 'state_ahead':
        return place('b', 'b.txt', 'state_ahead', error_cid=CID.hex(), error_node=NODE.hex())
    return place('b', 'b.txt', kind)


class TestRefusalThenStop(unittest.TestCase):

    def test_the_stop_is_shown(self):
        got = {}
        for refusal in REFUSALS:
            for stop, text in (('second_device', SECOND_DEVICE_B), ('state_ahead', AHEAD_B)):
                v = card(place('a', 'a.txt', refusal), stopped_b(stop))
                got[(refusal, stop)] = (v.number, v.title, v.lines, v.buttons)
        want = {}
        for refusal in REFUSALS:
            for stop, text in (('second_device', SECOND_DEVICE_B), ('state_ahead', AHEAD_B)):
                want[(refusal, stop)] = (5, 'Changes waiting to be saved', [text, 'b.txt · Waiting to be written'], [])
        self.assertEqual(want, got)

    def test_the_stop_stored_first(self):
        v = card(stopped_b('state_ahead'), place('a', 'a.txt', 'gone'))
        self.assertEqual((5, [AHEAD_B, 'b.txt · Waiting to be written'], []), (v.number, v.lines, v.buttons))


class TestRefusalThenPlainPlace(unittest.TestCase):

    def test_the_place_without_an_error_is_named(self):
        got = {}
        for refusal in REFUSALS:
            v = card(place('a', 'a.txt', refusal), place('x', 'x.txt'))
            got[refusal] = (v.number, v.lines, v.buttons)
        self.assertEqual({r: (5, [NEW_CHANNEL, 'x.txt · Waiting to be written'], SAVE_NOW) for r in REFUSALS}, got)


class TestLockedStaysFirst(unittest.TestCase):

    def test_a_locked_wallet(self):
        v = card(place('a', 'a.txt', 'gone'), stopped_b('second_device'), locked=True)
        self.assertEqual((5, UNLOCK), (v.number, v.lines[0]))

    def test_a_place_waiting_for_the_unlock_before_a_stop(self):  # the old card said so: it stays
        v = card(place('l', 'l.txt', 'locked'), stopped_b('second_device'))
        self.assertEqual((5, [UNLOCK, 'l.txt · Waiting to be written'], SAVE_NOW), (v.number, v.lines, v.buttons))

    def test_a_place_waiting_for_the_unlock_after_a_refusal(self):
        v = card(place('a', 'a.txt', 'gone'), place('l', 'l.txt', 'locked'))
        self.assertEqual((5, [UNLOCK, 'l.txt · Waiting to be written'], SAVE_NOW), (v.number, v.lines, v.buttons))


class TestUnchanged(unittest.TestCase):
    """controls: what the card said before BR-398 and says after it"""

    def test_two_places_without_errors(self):
        v = card(place('x', 'x.txt'), place('y', 'y.txt'))
        self.assertEqual((5, [NEW_CHANNEL, 'x.txt · Waiting to be written'], SAVE_NOW), (v.number, v.lines, v.buttons))

    def test_a_lone_place_without_an_error(self):
        v = card(place('x', 'x.txt', written_ts=0))
        self.assertEqual((5, [NEW_CHANNEL, 'x.txt · Waiting to be written'], SAVE_NOW), (v.number, v.lines, v.buttons))

    def test_a_lone_stopped_place(self):
        v = card(stopped_b('second_device'))
        self.assertEqual((5, [SECOND_DEVICE_B, 'b.txt · Waiting to be written'], []), (v.number, v.lines, v.buttons))

    def test_a_stop_before_a_refusal(self):
        v = card(stopped_b('second_device'), place('a', 'a.txt', 'no_access'))
        self.assertEqual((5, [SECOND_DEVICE_B, 'b.txt · Waiting to be written'], []), (v.number, v.lines, v.buttons))


class TestNoRefusedPlaceOnTheCard(unittest.TestCase):

    def test_every_mix(self):
        kinds = (None, 'io', 'locked') + REFUSALS + STOPS
        written = place('w', 'w.txt', written_hash=H.hex(), written_ids=[CID.hex()], written_ts=1, verified_ts=1)
        seen5 = 0
        bad = []
        for n in (2, 3):
            for combo in itertools.product(kinds, repeat=n):
                places = [place('p%d' % i, 'p%d.txt' % i, k) if k != 'state_ahead'
                          else place('p%d' % i, 'p%d.txt' % i, k, error_cid=CID.hex(), error_node=NODE.hex())
                          for i, k in enumerate(combo)]
                for extra in ([], [written]):
                    v = card(*(places + extra), verified={'w'})
                    if v.number != 5:
                        continue
                    seen5 += 1
                    named = v.lines[1].split(' · ')[0]
                    kind = dict(('p%d.txt' % i, k) for i, k in enumerate(combo)).get(named)
                    # a stop, or a place waiting for the unlock («locked» stays first): the first of them is named
                    first_stop = next(('p%d.txt' % i for i, k in enumerate(combo) if k in STOPS + ('locked',)), None)
                    if kind in REFUSALS or (first_stop and named != first_stop):
                        bad.append((combo, bool(extra), named))
        print('state-5 cards checked:', seen5)
        self.assertEqual([], bad)
        self.assertNotEqual(0, seen5)
