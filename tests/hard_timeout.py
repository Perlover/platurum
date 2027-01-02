"""A hard end for a cell that stands still: also in a call that blocks the main thread (a lock that is never let go)."""
import signal


class HardTimeout:
    """a mixin, first in the list of bases"""
    HARD_TIMEOUT = 120  # a guard, never an assertion about time

    def setUp(self):
        def end(_signum, _frame):
            raise AssertionError(f'the cell stood still for {self.HARD_TIMEOUT} s')
        before = signal.signal(signal.SIGALRM, end)
        signal.alarm(self.HARD_TIMEOUT)
        self.addCleanup(signal.signal, signal.SIGALRM, before)
        self.addCleanup(signal.alarm, 0)
        super().setUp()
