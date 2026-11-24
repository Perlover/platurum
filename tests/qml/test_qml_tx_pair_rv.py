"""Cold review of track tx-pair, the reviewer's cell: the range filter of the id rule (_free_tx_notification_id).

getActiveNotifications lists ALL of the app's entries. That includes 0 (the app in front, the log), 1 (an incoming
channel), 2 (the payment hold's service) and 3 (the channel watch). When all ten entries of the range are shown, the
entry replaced is the oldest entry OF THE RANGE. An older entry with another id is never taken. The expected id is a
hand-picked literal: 104 is put first among the ten.
"""
from .test_qml_tx_pair import _Case, received


class TestTheRangeFilter(_Case):

    async def test_an_older_entry_outside_the_range_is_never_taken(self):
        self.clock[0] = 400.0
        self.shade.put(1, 'Another node opened a channel')  # the incoming channel: posted first, still shown
        self.clock[0] = 401.0
        self.shade.put(2, 'payment hold')  # the hold's service
        for i, nid in enumerate((104, 100, 101, 102, 103, 105, 106, 107, 108, 109)):
            self.clock[0] = 500.0 + i  # 104 is the oldest of the range
            self.shade.put(nid, 'old %d' % nid)
        self.clock[0] = 1000.0
        w = await self.wallet()
        self.leave()
        self.receive(w, '21', 10_000)
        await self.run_loop(qt=False)
        self.assertEqual([(104, received('10 000'))], self.shade.notify_calls)
        self.assertEqual('Another node opened a channel', self.shade.entries[1])
        self.assertEqual('payment hold', self.shade.entries[2])
