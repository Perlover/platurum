"""Platurum, BR-479 (brief batch-111a item 3): the opening window's own line in the log when an opening ends.

The real QEChannelOpener and its open thread (the scaffold of test_qml_open_result_note.py: a stand-in lnworker whose
open_channel raises what the core raises at that point). «Cancel opening» — the real ChannelOpeningCancelled of
gui/qml/qechannelgate.py with its real text — is one INFO record of the opener, no record at ERROR or above, no
exc_info; the window still gets the same error text (channelOpenError). The reverse side: the node's refusal is still
«Problem opening channel» at ERROR through logger.exception, as before. The expected texts are written here by hand.
"""
import logging

from electrum.gui.qml.qechannelgate import ChannelOpeningCancelled

from .test_qml_open_result_note import _NoteCase

OPENER_LOGGER = 'electrum.gui.qml.qechannelopener'


class _Records(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.INFO)
        self.records = []

    def emit(self, record):
        if record.name == OPENER_LOGGER:
            self.records.append(record)


class TestTheOpenersLine(_NoteCase):

    def _open(self, exc):
        h = _Records()
        logging.getLogger('electrum').addHandler(h)
        self.addCleanup(logging.getLogger('electrum').removeHandler, h)
        told = []
        self.opener.channelOpenError.connect(told.append)
        self.open_with(raises=exc)
        return told, [(r.levelno, r.getMessage(), r.exc_info) for r in h.records]

    def test_cancel_opening_is_one_info_line(self):
        told, records = self._open(ChannelOpeningCancelled('Opening cancelled. Your funds have not moved.'))
        self.assertEqual(['Opening cancelled. Your funds have not moved.'], told)
        self.assertEqual([(logging.INFO, 'opening cancelled by the user: Opening cancelled. Your funds have not moved.',
                           None)], records)

    def test_a_refusal_of_the_node_is_still_a_problem_at_error(self):
        exc = Exception('remote peer sent error: channel too small')
        told, records = self._open(exc)
        self.assertEqual(['remote peer sent error: channel too small'], told)
        # logged as before, by logger.exception (in the open thread's `finally`, past its `except`: the record's
        # exc_info is the thread's state then, which logging prints as «NoneType: None» — unchanged by BR-479)
        self.assertEqual([(logging.ERROR, 'Problem opening channel: remote peer sent error: channel too small', True)],
                         [(lvl, msg, info is not None) for lvl, msg, info in records])
